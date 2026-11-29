"""Optional AIPerf integration check; no GPU and no performance conclusions.

Run with the isolated .venv-aiperf Python. Uses a real trace prefix with explicitly
compressed arrival gaps, but a protocol fixture in place of model inference.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from admission_lab.gateway import make_gateway
from fixture_backend import fixture


def run(source, tokenizer_path, out):
    from transformers import AutoTokenizer
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a new empty output directory')
    out.mkdir(parents=True, exist_ok=True)
    with Path(source).open() as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames
        rows = [row for _, row in zip(range(8), reader)]
    if len(rows) != 8:
        raise ValueError('need at least eight input rows')
    # This smoke test compresses gaps by 1000, not token lengths or fixture time.
    first = float(rows[0]['Timestamp'])
    with (out/'smoke.csv').open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields); writer.writeheader()
        for row in rows:
            writer.writerow(dict(row, Timestamp=(float(row['Timestamp'])-first)/1000))
    tokenizer = AutoTokenizer.from_pretrained(tokenizer_path, local_files_only=True)
    backend = fixture(.01)
    bt = threading.Thread(target=backend.serve_forever, daemon=True); bt.start()
    base = 'http://127.0.0.1:%d' % backend.server_port
    gateway = make_gateway(base, 'thesis-model', concurrency=2, queue_limit=128)
    gt = threading.Thread(target=gateway.serve_forever, daemon=True); gt.start()
    report = dict(execution='http-fixture-not-inference', aiperf_version='0.14.0',
                  source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),
                  smoke_time_scale=.001, requests_per_route=8, routes={})
    try:
        for route, url in [('direct', base), ('gateway', 'http://127.0.0.1:%d' % gateway.server_port)]:
            before = len(backend.calls)
            command = [str(Path(sys.executable).parent/'aiperf'), 'profile',
                '--model', 'thesis-model', '--tokenizer', str(tokenizer_path),
                '--endpoint-type', 'chat', '--streaming', '--url', url,
                '--input-file', str(out/'smoke.csv'),
                '--custom-dataset-type', 'burst_gpt_trace', '--fixed-schedule',
                '--apply-chat-template', '--random-seed', '42',
                '--use-legacy-max-tokens',
                '--extra-inputs', 'ignore_eos:true', 'temperature:0',
                '--no-server-metrics', '--no-gpu-telemetry', '--ui', 'none',
                '--workers-max', '1', '--export-level', 'raw', '--no-auto-plot',
                '--artifact-dir', str(out/route)]
            env = dict(os.environ, HF_HUB_OFFLINE='1', TOKENIZERS_PARALLELISM='false',
                       AIPERF_DATASET_MMAP_CACHE_DIR=str((out.parent/'aiperf-cache').resolve()))
            result = subprocess.run(command, text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=120, env=env)
            (out/(route+'-command.json')).write_text(json.dumps(command, indent=2)+'\n')
            (out/(route+'.log')).write_text(result.stdout)
            calls = backend.calls[before:]
            (out/(route+'-payloads.json')).write_text(json.dumps(calls, indent=2)+'\n')
            if result.returncode != 0 or len(calls) != len(rows):
                raise RuntimeError('%s replay failed; inspect retained log' % route)
            lengths = [len(tokenizer.apply_chat_template(c['messages'], tokenize=True,
                           add_generation_prompt=True, return_dict=False)) for c in calls]
            bare_lengths = [len(tokenizer.encode(c['messages'][0]['content'])) for c in calls]
            # HTTP receipt order can differ from trace order for simultaneous sends.
            assert sorted(c.get('max_tokens') for c in calls) == sorted(int(r['Response tokens']) for r in rows)
            assert all(c.get('ignore_eos') is True for c in calls)
            exports = [json.loads(line) for line in (out/route/'profile_export.jsonl').read_text().splitlines()]
            assert len(exports) == 8 and not any(r.get('error') for r in exports)
            report['routes'][route] = dict(returncode=result.returncode, offered=len(rows),
                received=len(calls), input_target=[int(r['Request tokens']) for r in rows],
                actual_templated_input_tokens=lengths,
                actual_bare_input_tokens=bare_lengths,
                bare_input_lengths_match_as_multiset=sorted(bare_lengths)==sorted(int(r['Request tokens']) for r in rows),
                output_caps=[c.get('max_tokens') for c in calls],
                forced_output_control=all(c.get('ignore_eos') is True for c in calls),
                payload_set_sha256=hashlib.sha256(json.dumps(sorted(json.dumps(c,sort_keys=True) for c in calls)).encode()).hexdigest(),
                max_credit_to_dispatch_s=max((r['metadata']['request_start_ns']-r['metadata']['credit_issued_ns'])/1e9 for r in exports))
            assert report['routes'][route]['bare_input_lengths_match_as_multiset']
            assert all(n+c['max_tokens']<=4096 for n,c in zip(lengths,calls))
            report['routes'][route]['prompt_set_sha256']=hashlib.sha256(json.dumps(
                sorted(json.dumps(c['messages'],sort_keys=True) for c in calls)).encode()).hexdigest()
        report['gateway_idle'] = gateway.gate.snapshot()
        assert report['gateway_idle']['active'] == report['gateway_idle']['waiting'] == 0
        assert report['routes']['direct']['prompt_set_sha256']==report['routes']['gateway']['prompt_set_sha256']
        assert report['routes']['direct']['payload_set_sha256']==report['routes']['gateway']['payload_set_sha256']
        (out/'verification.json').write_text(json.dumps(report, indent=2)+'\n')
    finally:
        for server, thread in [(gateway, gt), (backend, bt)]:
            server.shutdown(); server.server_close(); thread.join()
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--tokenizer', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.source, args.tokenizer, args.out), indent=2))
