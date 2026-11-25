"""Scheduled streaming chat requests: works directly with vLLM or through gateway."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import statistics
import math
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def send(base,model,prompt,max_tokens=64,scheduled=None,timeout=120,service_class=None,deadline_at=None):
    if scheduled is not None:
        time.sleep(max(0,scheduled-time.monotonic()))
    start=time.monotonic()
    row=dict(status='error',http_status=None,latency_s=None,ttft_s=None,
             dispatch_lag_s=max(0,start-scheduled) if scheduled else 0,
             queue_wait_s=None,text='',done=False,usage=None,finish_reason=None)
    body=dict(model=model,messages=[dict(role='user',content=prompt)],
              max_tokens=max_tokens,stream=True,temperature=0,
              stream_options={'include_usage':True})
    if service_class is not None:
        body['service_class']=service_class
    if deadline_at is not None:
        remaining=deadline_at-start
        if not math.isfinite(remaining) or remaining <= 0:
            row.update(status='expired',latency_s=time.monotonic()-start,expired_before_send=True)
            return row
        body['deadline_after_s']=remaining
    try:
        request=Request(base.rstrip('/')+'/v1/chat/completions',
                        data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        with urlopen(request,timeout=timeout) as response:
            row['http_status']=response.status
            row['request_id']=response.headers.get('X-Request-ID')
            row['queue_wait_s']=response.headers.get('X-Gateway-Queue-Seconds')
            for line in response:
                if not line.startswith(b'data:'):
                    continue
                data=line[5:].strip()
                if data==b'[DONE]':
                    row['done']=True; break
                chunk=json.loads(data)
                if 'error' in chunk:
                    raise ValueError('stream_error')
                if chunk.get('usage') is not None:
                    row['usage']=chunk['usage']
                choices=chunk.get('choices',[])
                if choices and choices[0].get('finish_reason') is not None:
                    row['finish_reason']=choices[0]['finish_reason']
                text=choices[0].get('delta',{}).get('content','') if choices else ''
                if text:
                    if row['ttft_s'] is None:
                        row['ttft_s']=time.monotonic()-start
                    row['text']+=text
            row['status']='completed' if row['done'] else 'incomplete'
    except HTTPError as exc:
        row['http_status']=exc.code
        row['status']='rejected' if exc.code==429 else 'expired' if exc.code==504 else 'error'
    except (OSError,ValueError) as exc:
        row['error_type']=type(exc).__name__
    row['latency_s']=time.monotonic()-start
    return row


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',default='http://127.0.0.1:8080')
    p.add_argument('--model',default='thesis-model')
    p.add_argument('--requests',type=int,default=20)
    p.add_argument('--rate',type=float,default=4)
    p.add_argument('--deadline',type=float,default=3)
    p.add_argument('--max-tokens',type=int,default=64)
    p.add_argument('--out',type=Path,default=Path('results-local/prompts.json'))
    a=p.parse_args()
    if not 1 <= a.requests <= 128 or a.rate<=0 or a.deadline<=0:
        p.error('requests 1..128; positive rate and deadline required')
    prompts=[('short','Explain reconciliation in one sentence.'),
             ('long','Explain the following system and its failure modes in detail: '+
              'A Kubernetes operator reconciles desired and observed state. '*40)]
    origin=time.monotonic()+.1
    def task(i):
        kind,prompt=prompts[i%2]
        return dict(id=i,kind=kind,**send(a.base,a.model,prompt,a.max_tokens,origin+i/a.rate))
    with ThreadPoolExecutor(max_workers=a.requests) as pool:
        rows=list(pool.map(task,range(a.requests)))
    timely=sum(r['status']=='completed' and r['latency_s']<=a.deadline for r in rows)
    summary=dict(offered=len(rows),completed=sum(r['status']=='completed' for r in rows),
                 rejected=sum(r['status']=='rejected' for r in rows),
                 expired=sum(r['status']=='expired' for r in rows),
                 errors=sum(r['status'] not in ('completed','rejected','expired') for r in rows),
                 timely=timely,timely_percent=100*timely/len(rows),deadline_s=a.deadline,
                 max_dispatch_lag_s=max(r['dispatch_lag_s'] for r in rows))
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(dict(config=vars(a)|{'out':str(a.out)},summary=summary,requests=rows),indent=2)+'\n')
    print(json.dumps(summary,indent=2))
    if len(rows)==1:
        print(rows[0]['text'])
