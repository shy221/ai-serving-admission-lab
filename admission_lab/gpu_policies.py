"""Paired finite real-HTTP policy trials. Run on the private GPU host."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import threading
import time
from urllib.request import urlopen
from .gateway import make_gateway, Journal
from .pet_workload import VERSION, workload, fingerprint, prompt
from .pet_experiment import http_replay, summarize
from .policies import POLICIES
from .prompt_load import send


def run(backend, model, out, requests=96, repeats=4, scale=.01, fixture=False):
    if not 1<=requests<=128 or not 1<=repeats<=8 or scale<=0:
        raise ValueError('requests 1..128; repeats 1..8; positive scale required')
    out=Path(out)
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a new empty output directory to preserve previous results')
    out.mkdir(parents=True,exist_ok=True)
    with urlopen(backend.rstrip('/')+'/v1/models',timeout=10) as response:
        models=json.load(response)
    if not any(item['id']==model for item in models.get('data',[])):
        raise ValueError('expected served model not present')
    hardware=None
    if not fixture:
        hardware=subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version,memory.total',
                                          '--format=csv,noheader'],text=True).strip()
    config=dict(workload_version=VERSION,execution='http-fixture' if fixture else 'real-gpu-http',
        started_utc=datetime.now(timezone.utc).isoformat(),backend=backend,model=model,
        hardware=hardware,python=platform.python_version(),requests_per_run=requests,
        repeats=repeats,arrival_scale=scale,inference_time_scaled=False,
        concurrency=2,queue_limit=128,queue_timeout_s=120,
        aging_interval_s=450*scale,staff_completion_budget_s=300*scale,
        deadline_window_s=60*scale,customer_first_text_target_s=2,
        source_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in Path(__file__).parent.glob('*.py')})
    (out/'config.json').write_text(json.dumps(config,indent=2)+'\n')
    (out/'models.json').write_text(json.dumps(models,indent=2)+'\n')
    def metrics():
        with urlopen(backend.rstrip('/')+'/metrics',timeout=10) as response:
            return response.read().decode()
    # Warm all 36 prompt combinations once, with two simultaneous requests.
    combinations=[(cls,i,o,v)for cls in ('customer','staff','routine')
                  for i in ('short','long')for o in ('short','long')for v in range(3)]
    def warm(item):
        cls,i,o,v=item
        return send(backend,model,prompt(cls,i,o,v),32 if o=='short' else 128)
    with ThreadPoolExecutor(max_workers=2) as pool:
        warmup=list(pool.map(warm,combinations))
    (out/'warmup.json').write_text(json.dumps(warmup,indent=2)+'\n')
    if any(r['status']!='completed' for r in warmup):
        raise RuntimeError('warmup failed; evidence retained, trials not started')
    servers={}; summaries=[]
    try:
        for policy in POLICIES:
            server=make_gateway(backend,model,2,128,120,60,0,
                Journal(out/(policy+'-events.jsonl')),policy,450*scale,60*scale)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            servers[policy]=(server,thread)
        for repeat in range(repeats):
            trace=workload(repeat,.6)[:requests]
            order=list(POLICIES[repeat%len(POLICIES):]+POLICIES[:repeat%len(POLICIES)])
            for policy in order:
                server=servers[policy][0]
                assert all(s.gate.snapshot()['active']==s.gate.snapshot()['waiting']==0 for s,_ in servers.values())
                before=metrics()
                rows=http_replay(trace,'http://127.0.0.1:%d'%server.server_port,model,scale)
                end=time.monotonic()+5
                while server.gate.snapshot()['active'] and time.monotonic()<end:
                    time.sleep(.01)
                assert server.gate.snapshot()['active']==server.gate.snapshot()['waiting']==0
                data=dict(repeat=repeat,policy=policy,order=order,workload_sha256=fingerprint(trace),
                    execution=config['execution'],arrival_scale=scale,inference_time_scaled=False,
                    gateway=server.gate.snapshot(),classes=summarize(rows),requests=rows)
                for cls,summary in data['classes'].items():
                    summary['wait_over_scaled_900s']=sum(r['status']=='completed' and
                        r['service_class']==cls and r['wait_s'] is not None and r['wait_s']>900*scale for r in rows)
                (out/f'{repeat}-{policy}.json').write_text(json.dumps(data,indent=2)+'\n')
                (out/f'{repeat}-{policy}-metrics-before.txt').write_text(before)
                (out/f'{repeat}-{policy}-metrics-after.txt').write_text(metrics())
                summaries.append({k:v for k,v in data.items() if k!='requests'})
                (out/'summaries.json').write_text(json.dumps(summaries,indent=2)+'\n')
                print(json.dumps(dict(repeat=repeat,policy=policy,
                    outcomes={c:{k:data['classes'][c][k]for k in ('offered','completed','rejected','expired','errors')}
                              for c in ('customer','staff','routine')})),flush=True)
    finally:
        for server,thread in servers.values():
            server.shutdown();server.server_close();thread.join()
    (out/'finished.json').write_text(json.dumps(dict(finished_utc=datetime.now(timezone.utc).isoformat(),
        trials=len(summaries),all_gateways_drained=True),indent=2)+'\n')
    return summaries


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend',default='http://127.0.0.1:8000')
    p.add_argument('--model',default='thesis-model')
    p.add_argument('--requests',type=int,default=96)
    p.add_argument('--repeats',type=int,default=4)
    p.add_argument('--arrival-scale',type=float,default=.01)
    p.add_argument('--fixture',action='store_true',help='Explicitly label protocol-only verification')
    p.add_argument('--out',type=Path,default=Path('results-local/real-gpu-pet'))
    a=p.parse_args()
    run(a.backend,a.model,a.out,a.requests,a.repeats,a.arrival_scale,a.fixture)
