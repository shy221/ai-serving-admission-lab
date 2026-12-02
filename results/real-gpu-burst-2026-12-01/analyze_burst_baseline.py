"""Derive auditable per-trial statistics from the exported real-GPU evidence."""
import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path
import statistics


def p95(values):
    return sorted(values)[math.ceil(.95*len(values))-1] if values else None


def analyze(root):
    root=Path(root)
    summaries=json.loads((root/'summaries.json').read_text())
    result=[]
    for trial in summaries:
        folder=root/('%d-%s'%(trial['repeat'],trial['route']))
        records=json.loads((folder/'requests.json').read_text())
        assert len(records)==trial['offered']==977
        assert sorted(r['index'] for r in records)==list(range(977))
        done=[r for r in records if not r['error']]
        first=[r['first_text_ms']/1000 for r in done if r['first_text_ms'] is not None]
        error_types=Counter(r['error']['type'] for r in records if r['error'])
        errors_429=sum('429' in json.dumps(r['error']) for r in records if r['error'])
        samples=[json.loads(line) for line in (folder/'samples.jsonl').read_text().splitlines()]
        def maximum(key):
            values=[s[key] for s in samples if s.get(key) is not None]
            return max(values) if values else None
        waits=[]
        if trial['route']!='direct':
            events=[json.loads(line) for line in (root/(trial['route']+'-events.jsonl')).read_text().splitlines()]
            ids={r['metadata']['x_request_id'] for r in records}
            events=[e for e in events if e.get('client_request_id') in ids]
            assert len(events)==len(records),(trial['route'],len(events),len(records))
            waits=[e['queue_wait_s'] for e in events if e.get('queue_wait_s') is not None]
        result.append(dict(repeat=trial['repeat'],route=trial['route'],
            offered=len(records),completed=len(done),errors=len(records)-len(done),
            rejections_429=errors_429,error_types=dict(error_types),
            timely_first_text=sum(v<=2 for v in first),
            timely_first_text_percent=100*sum(v<=2 for v in first)/len(records),
            mean_first_text_s=statistics.mean(first) if first else None,
            p95_first_text_s=p95(first),
            p95_complete_s=p95([r['latency_ms']/1000 for r in done if r['latency_ms'] is not None]),
            max_engine_running=maximum('running'),max_engine_waiting=maximum('waiting'),
            max_gateway_waiting=max((s['gateway']['waiting'] for s in samples if s.get('gateway')),default=0),
            p95_gateway_wait_s=p95(waits),
            token_length_mismatches=trial['token_length_mismatches'],
            max_credit_to_dispatch_s=max(r['credit_to_dispatch_s'] for r in records),
            replay_schedule=trial['replay_schedule']))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    a=p.parse_args()
    print(json.dumps(analyze(a.root),indent=2))
