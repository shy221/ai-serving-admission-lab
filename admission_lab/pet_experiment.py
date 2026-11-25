"""Policy comparison in simulated time; optionally replay one trace over HTTP."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import heapq
import hashlib
import json
import math
from pathlib import Path
import platform
import time
from datetime import datetime, timezone
from urllib.request import urlopen
from .pet_workload import VERSION, workload, fingerprint, prompt
from .policies import CLASSES, POLICIES, rank, validate
from .prompt_load import send


def simulate(trace, policy='fifo', concurrency=2, queue_limit=128, aging_interval=450., deadline_window=60.):
    validate(policy,aging_interval,deadline_window)
    if concurrency<1 or queue_limit<0:
        raise ValueError('invalid capacity')
    pending=[]; running=[]; rows=[]; i=0; now=0.
    def start(row):
        row.update(status='completed',start=now,end=now+row['service'],
                   wait_s=now-row['arrival'],ttft_s=now-row['arrival']+row['prefill'],
                   latency_s=now-row['arrival']+row['service'])
        heapq.heappush(running,(row['end'],row['id']))
    while i<len(trace) or running or pending:
        now=min(trace[i]['arrival'] if i<len(trace) else float('inf'),
                running[0][0] if running else float('inf'))
        while running and running[0][0]<=now:
            heapq.heappop(running)
        while pending and len(running)<concurrency:
            selected=min(pending,key=lambda r:rank(r,now,policy,aging_interval,deadline_window))
            pending.remove(selected);start(selected)
        while i<len(trace) and trace[i]['arrival']==now:
            row=dict(trace[i],status='rejected',start=None,end=None,
                     wait_s=None,ttft_s=None,latency_s=None)
            rows.append(row); i+=1
            if len(running)<concurrency:
                start(row)
            elif len(pending)<queue_limit:
                pending.append(row)
            assert len(pending)<=queue_limit and len(running)<=concurrency
    assert len(rows)==len(trace)
    assert all(r['status'] in ('completed','rejected') for r in rows)
    return rows


def percentile(values,p):
    return sorted(values)[math.ceil(p*len(values))-1] if values else None


def summarize(rows):
    result={}
    for cls in CLASSES:
        group=[r for r in rows if r['service_class']==cls]
        done=[r for r in group if r['status']=='completed']
        staff_on_time=sum(r['arrival']+r.get('dispatch_lag_s',0)+r['latency_s']<=r['completion_deadline'] for r in done) if cls=='staff' else None
        result[cls]=dict(offered=len(group),completed=len(done),rejected=sum(r['status']=='rejected' for r in group),
            expired=sum(r['status']=='expired' for r in group),
            errors=sum(r['status'] not in ('completed','rejected','expired') for r in group),
            p95_ttft_s=percentile([r['ttft_s'] for r in done if r['ttft_s'] is not None],.95),
            p95_wait_s=percentile([r['wait_s'] for r in done if r['wait_s'] is not None],.95),
            max_wait_s=max((r['wait_s'] for r in done if r['wait_s'] is not None),default=None),
            # Two seconds is an experimental first-text target, not an agreed business SLA.
            first_text_within_2s=sum(r['ttft_s'] is not None and r['ttft_s']<=2 for r in done),
            staff_deadline_success=staff_on_time,
            wait_over_600s=sum(r['wait_s'] is not None and r['wait_s']>600 for r in done),
            wait_over_900s=sum(r['wait_s'] is not None and r['wait_s']>900 for r in done))
        assert sum(result[cls][k] for k in ('completed','rejected','expired','errors'))==len(group)
    return result


def http_replay(trace,base,model,scale):
    """Replay a finite prefix. Only client schedule/deadline are scaled, not inference."""
    origin=time.monotonic()+.1
    def task(item):
        row=send(base,model,prompt(item['service_class'],item['input_size'],item['output_size'],item['prompt_variant']),
                 item['max_tokens'],origin+item['arrival']*scale,service_class=item['service_class'],
                 deadline_at=origin+item['completion_deadline']*scale if item['completion_deadline'] is not None else None)
        row['wait_s']=float(row['queue_wait_s']) if row['queue_wait_s'] is not None else None
        deadline=item['completion_deadline']
        return dict(item,**row,completion_deadline=deadline*scale if deadline is not None else None,
                    arrival=item['arrival']*scale)
    with ThreadPoolExecutor(max_workers=len(trace)) as pool:
        return list(pool.map(task,trace))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seeds',type=int,default=20)
    p.add_argument('--aging-interval',type=float,default=450.)
    p.add_argument('--deadline-window',type=float,default=60.)
    p.add_argument('--out',type=Path,default=Path('results-local/pet-policies'))
    p.add_argument('--http-base',help='Optional existing gateway; its policy is configured separately')
    p.add_argument('--http-only',action='store_true',help='Skip the simulation sweep')
    p.add_argument('--model',default='thesis-model')
    p.add_argument('--http-requests',type=int,default=40)
    p.add_argument('--arrival-scale',type=float,default=.01)
    a=p.parse_args()
    if a.seeds<1 or not 1<=a.http_requests<=128 or a.arrival_scale<=0:
        p.error('positive seeds/scale and HTTP requests 1..128 required')
    if a.http_only and not a.http_base:
        p.error('--http-only requires --http-base')
    validate('deadline',a.aging_interval,a.deadline_window)
    a.out.mkdir(parents=True,exist_ok=True)
    summaries=[]; traces=[]
    for share in (.25,.6,.85):
        for seed in range(0 if a.http_only else a.seeds):
            trace=workload(seed,share)
            traces.append(dict(seed=seed,customer_share=share,sha256=fingerprint(trace),requests=len(trace)))
            for policy in POLICIES:
                rows=simulate(trace,policy,aging_interval=a.aging_interval,deadline_window=a.deadline_window)
                summaries.append(dict(seed=seed,customer_share=share,policy=policy,classes=summarize(rows)))
                if seed==0 and share==.6:
                    (a.out/f'{policy}-seed0.json').write_text(json.dumps(rows,indent=2)+'\n')
    (a.out/'summaries.json').write_text(json.dumps(summaries,indent=2)+'\n')
    (a.out/'trace-manifest.json').write_text(json.dumps(traces,indent=2)+'\n')
    (a.out/'config.json').write_text(json.dumps(dict(workload_version=VERSION,seeds=a.seeds,
        policies=POLICIES,concurrency=2,queue_limit=128,aging_interval_s=a.aging_interval,
        deadline_window_s=a.deadline_window,
        python=platform.python_version(),execution='http-replay' if a.http_only else 'simulation',staff_deadline_s=300,
        interactive_first_text_target_s=2,recorded_at_utc=datetime.now(timezone.utc).isoformat(),
        source_sha256={name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                       for name in ('pet_experiment.py','pet_workload.py','policies.py','gateway.py','prompt_load.py')}),indent=2)+'\n')
    if a.http_base:
        trace=workload(0,.6)[:a.http_requests]
        rows=http_replay(trace,a.http_base,a.model,a.arrival_scale)
        with urlopen(a.http_base.rstrip('/')+'/metrics',timeout=5) as response:
            gateway_config=json.load(response)
        (a.out/'http-replay.json').write_text(json.dumps(dict(base=a.http_base,arrival_scale=a.arrival_scale,
            gateway_config=gateway_config,workload_sha256=fingerprint(trace),
            inference_time_scaled=False,requests=rows,classes=summarize(rows)),indent=2)+'\n')
    print('Saved %d policy/seed/mix comparisons; model inference not used for simulation.'%len(summaries))
