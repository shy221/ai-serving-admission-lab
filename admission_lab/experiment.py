"""Reproduce simulation sweep and a real local HTTP load experiment."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import json
import platform
from pathlib import Path
import statistics
import threading
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from .simulation import workload, simulate, check
from .server import make_server

LIMITS = [1, 2, 3, 5, 10, None]

def write_csv(path, rows):
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)

def score(rows, deadline):
    timely = sum(r['status'] == 'completed' and r['latency'] <= deadline for r in rows)
    late = sum(r['status'] == 'completed' and r['latency'] > deadline for r in rows)
    rejected = sum(r['status'] == 'rejected' for r in rows)
    expired = sum(r['status'] == 'expired' for r in rows)
    errors = len(rows)-timely-late-rejected-expired
    return dict(offered=len(rows), timely=timely, late=late, rejected=rejected,
                expired=expired, errors=errors, timely_percent=100*timely/len(rows))

def simulation(out, seeds):
    rows = []
    for seed in range(seeds):
        trace = workload(seed)
        for limit in LIMITS:
            result = simulate(trace, limit)
            check(trace, result, limit)
            rows.append(dict(seed=seed, limit=str(limit), **score(result, 3.)))
    write_csv(out/'simulation-runs.csv', rows)
    summary = []
    for limit in LIMITS:
        group = [r['timely_percent'] for r in rows if r['limit'] == str(limit)]
        summary.append(dict(limit=str(limit), seeds=seeds,
            mean_timely_percent=statistics.mean(group), min_timely_percent=min(group),
            max_timely_percent=max(group), stdev_timely_percent=statistics.stdev(group) if len(group)>1 else 0))
    write_csv(out/'simulation-summary.csv', summary)
    return summary

def http_run(limit, repeat, scale, out):
    # 72 spaces is effectively unlimited for this finite 72-request trace.
    server = make_server(72 if limit is None else limit)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = 'http://127.0.0.1:%d/work' % server.server_port
    origin = time.monotonic()+.1

    def send(request):
        target = origin+request['arrival']*scale
        time.sleep(max(0, target-time.monotonic()))
        sent = time.monotonic()
        data = json.dumps({'service_s': request['service']*scale}).encode()
        status, body = 0, {}
        try:
            try:
                response = urlopen(Request(url, data=data, headers={'Content-Type':'application/json'}), timeout=30)
            except HTTPError as exc:
                response = exc
            with response:
                status = response.code
                body = json.loads(response.read())
        except Exception as exc:
            body = dict(status='error', error=type(exc).__name__)
        elapsed = time.monotonic()-sent
        return dict(id=request['id'], kind=request['kind'], status=body['status'],
            http_status=status, latency=elapsed, scheduled_s=request['arrival']*scale,
            dispatch_lag_s=max(0,sent-target), server_wait_s=body.get('wait_s',''))
    try:
        with ThreadPoolExecutor(max_workers=72) as pool:
            rows = list(pool.map(send, workload(42)))
    finally:
        server.shutdown(); server.server_close(); server.engine.close(); thread.join()
    write_csv(out/f'http-cap-{limit}-repeat-{repeat}.csv', rows)
    return dict(limit=str(limit), repeat=repeat, time_scale=scale,
                deadline_wall_s=3*scale, **score(rows,3*scale),
                max_dispatch_lag_s=max(r['dispatch_lag_s'] for r in rows))

def chart(out, summary):
    bars = []
    for i,row in enumerate(summary):
        value = row['mean_timely_percent']; x = 95+i*110
        bars.append(f'<rect x="{x}" y="{260-2*value}" width="65" height="{2*value}" fill="#2563eb"/>')
        bars.append(f'<text x="{x}" y="{250-2*value}">{value:.1f}%</text>')
        bars.append(f'<text x="{x}" y="285">{row["limit"]}</text>')
    (out/'simulation.svg').write_text('''<svg xmlns="http://www.w3.org/2000/svg" width="800" height="340"><rect width="800" height="340" fill="white"/><g font-family="sans-serif" fill="#0f172a"><text x="35" y="25" font-size="19">Timely completions / all offered requests</text><text x="35" y="48">Simulation: mean across seeds; deadline 3 seconds</text><path d="M70 60 V260 H770" fill="none" stroke="gray"/>'''+''.join(bars)+'''<text x="160" y="320">Waiting-space limit (None = unlimited)</text></g></svg>''')

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seeds',type=int,default=100)
    parser.add_argument('--http',action='store_true')
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--scale',type=float,default=.05)
    parser.add_argument('--out',type=Path,default=Path('results'))
    args=parser.parse_args()
    if args.seeds<2 or args.repeats<1 or args.scale<=0:
        parser.error('seeds >=2, repeats >=1, scale >0 required')
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/'metadata.json').write_text(json.dumps(dict(
        recorded_at_utc=datetime.now(timezone.utc).isoformat(),
        python=platform.python_version(), platform=platform.platform(),
        seeds=args.seeds, deadline_simulated_s=3, http=args.http,
        repeats=args.repeats, scale=args.scale, http_seed=42,
        http_limit_order=[2,5,'None'], synthetic_backend=True),indent=2)+'\n')
    summary=simulation(args.out,args.seeds)
    chart(args.out,summary)
    print(json.dumps(summary,indent=2),flush=True)
    if args.http:
        http=[]
        for repeat in range(args.repeats):
            for limit in [2,5,None]:
                row=http_run(limit,repeat,args.scale,args.out)
                http.append(row); print(json.dumps(row),flush=True)
        write_csv(args.out/'http-summary.csv',http)
