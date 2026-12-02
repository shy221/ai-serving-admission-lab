"""Optional AIPerf four-route orchestration check; never runs a model."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys
import threading

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from admission_lab.burst_gpu import run
from fixture_backend import fixture


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--preflight',type=Path,required=True)
    p.add_argument('--tokenizer',required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    if a.out.exists():
        raise ValueError('use a new output directory')
    a.out.mkdir(parents=True)
    reader=csv.DictReader(a.source.open()); rows=[r for _,r in zip(range(3),reader)]
    with (a.out/'source.csv').open('w',newline='') as handle:
        writer=csv.DictWriter(handle,fieldnames=reader.fieldnames)
        writer.writeheader(); writer.writerows(rows)
    full=json.loads(a.preflight.read_text())
    # Compact token evidence for every row, plus all three acceptance payloads.
    document=dict(source_sha256=hashlib.sha256((a.out/'source.csv').read_bytes()).hexdigest(),
        bare_input_tokens_by_index=full['bare_input_tokens_by_index'][:3],
        templated_input_tokens_by_index=full['templated_input_tokens_by_index'][:3],
        acceptance_samples=[r for r in full['acceptance_samples'] if r['source_index']<3])
    if not document['acceptance_samples']:
        raise ValueError('preflight needs at least one sample from the first three rows')
    (a.out/'preflight.json').write_text(json.dumps(document))
    backend=fixture(.001); old_get=backend.RequestHandlerClass.do_GET
    def do_get(handler):
        if handler.path=='/metrics':
            handler.send_response(200);handler.end_headers()
            handler.wfile.write(b'vllm:num_requests_running 0\nvllm:num_requests_waiting 0\n')
        else:
            old_get(handler)
    backend.RequestHandlerClass.do_GET=do_get
    thread=threading.Thread(target=backend.serve_forever,daemon=True);thread.start()
    try:
        result=run(a.out/'source.csv',a.tokenizer,a.out/'preflight.json',a.out/'run',
                   'http://127.0.0.1:%d'%backend.server_port,repeats=1,fixture=True)
        assert len(result)==4 and sum(r['completed'] for r in result)==12
        print('FIXTURE_OK: four routes, twelve complete responses; no inference')
    finally:
        backend.shutdown();backend.server_close();thread.join()
