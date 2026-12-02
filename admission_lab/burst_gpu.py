"""Finite, paired BurstGPT concurrency baseline. Run inside the private GPU Pod.

Uses AIPerf for actual timed replay. --fixture is only an orchestrator check.
Does not provision or stop cloud resources.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from urllib.request import Request, urlopen

from .gateway import Journal, make_gateway


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def metric(text, name):
    values = [float(line.split()[-1]) for line in text.splitlines()
              if line.startswith(name+'{') or line.startswith(name+' ')]
    return sum(values) if values else None


def percentile(values, fraction):
    return sorted(values)[math.ceil(len(values)*fraction)-1] if values else None


def run(source, tokenizer, preflight, out, backend='http://127.0.0.1:8000',
        model='thesis-model', repeats=2, fixture=False):
    source, out = Path(source).resolve(), Path(out).resolve()
    if repeats not in (1, 2):
        raise ValueError('one or two paired passes supported')
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a new empty output directory')
    out.mkdir(parents=True, exist_ok=True)
    targets = list(csv.DictReader(source.open()))
    document = json.loads(Path(preflight).read_text())
    compact_preflight = isinstance(document,dict)
    if compact_preflight:
        if document.get('source_sha256') != digest(source):
            raise ValueError('preflight source hash mismatch')
        bare = document['bare_input_tokens_by_index']
        expected_input = {i:n for i,n in enumerate(document['templated_input_tokens_by_index'])}
        if len(bare)!=len(targets) or len(expected_input)!=len(targets):
            raise ValueError('preflight must cover the complete window')
        for i,row in enumerate(targets):
            if bare[i]!=int(row['Request tokens']) or expected_input[i]+int(row['Response tokens'])>4096:
                raise ValueError('preflight input/context mismatch')
        observations = document['acceptance_samples']
    else:
        observations = document
        expected_input = {}
    prepared = {}
    for item in observations:
        match = re.search(r'session_(\d+)$', item['correlation_id'] or '')
        if not match and item.get('source_index') is None:
            raise ValueError('preflight correlation missing source index')
        index = item['source_index'] if item.get('source_index') is not None else int(match[1])
        if index in prepared:
            raise ValueError('duplicate preflight source index')
        prepared[index] = item['body']
    if not compact_preflight and set(prepared) != set(range(len(targets))):
        raise ValueError('preflight must cover every source request exactly once')
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(tokenizer, local_files_only=True)
    for index, body in prepared.items():
        row = targets[index]
        bare = len(tok.encode(body['messages'][0]['content']))
        total = len(tok.apply_chat_template(body['messages'], tokenize=True,
                    add_generation_prompt=True, return_dict=False))
        if bare != int(row['Request tokens']) or body['max_tokens'] != int(row['Response tokens']):
            raise ValueError('preflight does not match original input/output lengths')
        if total+body['max_tokens'] > 4096 or len(json.dumps(body).encode()) > 65536:
            raise ValueError('preflight context/body envelope exceeded')
        if compact_preflight and expected_input[index]!=total:
            raise ValueError('acceptance sample disagrees with full-window token preflight')
        expected_input[index] = total
    config = dict(execution='http-fixture' if fixture else 'real-gpu-aiperf',
        started_utc=datetime.now(timezone.utc).isoformat(), source_sha256=digest(source),
        preflight_sha256=digest(preflight), requests_per_trial=len(targets),
        repeats=repeats, arrival_scale=1, prefix_caching='disabled for all routes',
        queue_limit=128, queue_timeout_s=120, upstream_timeout_s=90,
        model=model, backend=backend, tokenizer=str(tokenizer),
        aiperf_version=importlib.metadata.version('aiperf'),
        source_sha256_by_file={p.name:digest(p) for p in Path(__file__).parent.glob('*.py')})
    if not fixture:
        config['hardware'] = subprocess.check_output(['nvidia-smi',
            '--query-gpu=name,driver_version,memory.total','--format=csv,noheader'], text=True).strip()
        processes = subprocess.check_output(['ps','-eo','args'], text=True)
        model_processes = [line for line in processes.splitlines() if 'vllm serve' in line]
        if not model_processes or not any('--no-enable-prefix-caching' in line for line in model_processes):
            raise ValueError('launch vLLM with --no-enable-prefix-caching before this baseline')
        config['vllm_processes'] = model_processes
    (out/'config.json').write_text(json.dumps(config, indent=2)+'\n')

    def engine_metrics():
        with urlopen(backend+'/metrics', timeout=5) as response:
            return response.read().decode()

    def assert_idle():
        metrics = engine_metrics()
        for name in ('vllm:num_requests_running','vllm:num_requests_waiting'):
            if metric(metrics, name) != 0:
                raise RuntimeError('backend not verifiably idle: '+name)
        return metrics

    gateways = {}
    summaries = []
    try:
        for limit in (2, 4, 8):
            server = make_gateway(backend, model, limit, 128, 120, 90,
                journal=Journal(out/('gateway-%d-events.jsonl'%limit)))
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            gateways[limit] = (server, thread)
        # Acceptance and warmup are separate from measured traffic. Cover extremes.
        samples = sorted(prepared) if compact_preflight else sorted({0, len(targets)-1,
            max(prepared,key=lambda i:int(targets[i]['Request tokens'])),
            max(prepared,key=lambda i:int(targets[i]['Response tokens']))})
        accepted = []
        for route, url in [('direct', backend), ('gateway-2','http://127.0.0.1:%d'%gateways[2][0].server_port)]:
            for index in samples:
                body = dict(prepared[index], model=model, stream=False)
                body.pop('stream_options',None)
                with urlopen(Request(url+'/v1/chat/completions',data=json.dumps(body).encode(),
                    headers={'Content-Type':'application/json'}), timeout=120) as response:
                    result = json.load(response)
                usage = result.get('usage', {})
                accepted.append(dict(route=route,index=index,usage=usage))
                (out/'acceptance.json').write_text(json.dumps(accepted,indent=2)+'\n')
                if not fixture and (usage.get('prompt_tokens') != expected_input[index] or
                                    usage.get('completion_tokens') != int(targets[index]['Response tokens'])):
                    raise ValueError('real-model acceptance did not reproduce input/output length')
        (out/'acceptance.json').write_text(json.dumps(accepted,indent=2)+'\n')
        assert_idle()
        for repeat in range(repeats):
            order = [0,2,4,8] if repeat%2 == 0 else [8,4,2,0]
            for limit in order:
                route = 'direct' if limit == 0 else 'gateway-%d'%limit
                trial = out/('%d-%s'%(repeat,route)); trial.mkdir()
                url = backend if limit == 0 else 'http://127.0.0.1:%d'%gateways[limit][0].server_port
                (trial/'metrics-before.txt').write_text(assert_idle())
                stop = threading.Event()
                def sample():
                    with (trial/'samples.jsonl').open('w') as handle:
                        while not stop.is_set():
                            try:
                                text = engine_metrics()
                                row = dict(time_ns=time.time_ns(),
                                    running=metric(text,'vllm:num_requests_running'),
                                    waiting=metric(text,'vllm:num_requests_waiting'),
                                    cache_usage=metric(text,'vllm:kv_cache_usage_perc'),
                                    gateway=gateways[limit][0].gate.snapshot() if limit else None)
                            except OSError as exc:
                                row = dict(time_ns=time.time_ns(),error=type(exc).__name__)
                            handle.write(json.dumps(row)+'\n'); handle.flush()
                            stop.wait(1)
                sampler = threading.Thread(target=sample, daemon=True); sampler.start()
                artifacts = trial/'aiperf'
                command = [str(Path(sys.executable).parent/'aiperf'),'profile',
                    '--model',model,'--tokenizer',str(tokenizer),
                    '--endpoint-type','chat','--streaming','--url',url,
                    '--input-file',str(source),'--custom-dataset-type','burst_gpt_trace',
                    '--fixed-schedule','--apply-chat-template','--random-seed','42',
                    '--use-legacy-max-tokens','--extra-inputs','ignore_eos:true','temperature:0',
                    '--request-timeout-seconds','180','--no-server-metrics','--no-gpu-telemetry',
                    '--ui','none','--workers-max','1','--export-level','raw','--no-auto-plot',
                    '--artifact-dir',str(artifacts)]
                env = dict(os.environ, HF_HUB_OFFLINE='1',TOKENIZERS_PARALLELISM='false',
                    AIPERF_DATASET_MMAP_CACHE_DIR=str(out/'aiperf-cache'))
                (trial/'command.json').write_text(json.dumps(command,indent=2)+'\n')
                print('START',repeat,route,flush=True)
                try:
                    with (trial/'aiperf.log').open('w') as handle:
                        result = subprocess.run(command, stdout=handle,stderr=subprocess.STDOUT,
                                                timeout=720,env=env)
                finally:
                    stop.set(); sampler.join()
                raw = [json.loads(line) for line in (artifacts/'profile_export.jsonl').read_text().splitlines()]
                indexes = [int(re.search(r'session_(\d+)$',r['metadata']['conversation_id'])[1]) for r in raw]
                if sorted(indexes) != list(range(len(targets))):
                    raise ValueError('missing or duplicated offered requests')
                compact = []
                mismatches = 0
                for record, index in zip(raw, indexes):
                    m = record.get('metrics', {}); meta = record['metadata']
                    values = {k:v.get('value') for k,v in m.items() if isinstance(v,dict)}
                    good = not record.get('error')
                    if good and not fixture:
                        mismatches += (values.get('usage_prompt_tokens') != expected_input[index] or
                                       values.get('usage_completion_tokens') != int(targets[index]['Response tokens']))
                    compact.append(dict(index=index,metadata=meta,error=record.get('error'),
                        first_text_ms=values.get('time_to_first_output_token'),
                        latency_ms=values.get('request_latency'),
                        prompt_tokens=values.get('usage_prompt_tokens'),
                        completion_tokens=values.get('usage_completion_tokens'),
                        credit_to_dispatch_s=(meta['request_start_ns']-meta['credit_issued_ns'])/1e9))
                (trial/'requests.json').write_text(json.dumps(compact,separators=(',',':'))+'\n')
                good = [r for r in compact if not r['error']]
                ttft = [r['first_text_ms']/1000 for r in good if r['first_text_ms'] is not None]
                summary = dict(repeat=repeat,route=route,offered=len(targets),
                    completed=len(good),errors=len(compact)-len(good),
                    first_text_within_2s=sum(v<=2 for v in ttft),
                    mean_first_text_s=sum(ttft)/len(ttft) if ttft else None,
                    p95_first_text_s=percentile(ttft,.95),
                    token_length_mismatches=mismatches,returncode=result.returncode,
                    max_credit_to_dispatch_s=max(r['credit_to_dispatch_s'] for r in compact))
                exported = json.loads((artifacts/'profile_export_aiperf.json').read_text())
                summary['replay_schedule'] = {k:v for k,v in exported.items() if k.startswith('replay_sched')}
                (trial/'metrics-after.txt').write_text(assert_idle())
                if limit and (gateways[limit][0].gate.snapshot()['active'] or gateways[limit][0].gate.snapshot()['waiting']):
                    raise RuntimeError('gateway failed to drain')
                summaries.append(summary)
                (out/'summaries.json').write_text(json.dumps(summaries,indent=2)+'\n')
                print('DONE',json.dumps(summary),flush=True)
                if mismatches:
                    raise ValueError('length control failed; retain evidence, stop comparisons')
    finally:
        for server, thread in gateways.values():
            server.shutdown(); server.server_close(); thread.join()
    (out/'finished.json').write_text(json.dumps(dict(trials=len(summaries),
        finished_utc=datetime.now(timezone.utc).isoformat()),indent=2)+'\n')
    return summaries


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--tokenizer',required=True)
    p.add_argument('--preflight',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--backend',default='http://127.0.0.1:8000')
    p.add_argument('--model',default='thesis-model')
    p.add_argument('--repeats',type=int,default=2)
    p.add_argument('--fixture',action='store_true')
    a=p.parse_args()
    run(a.source,a.tokenizer,a.preflight,a.out,a.backend,a.model,a.repeats,a.fixture)
