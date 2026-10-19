"""Identical offered workload; FIFO baseline versus five waiting spaces. No retries."""
import csv
import json
import math
import random
from pathlib import Path
from fractions import Fraction

OUT = Path(__file__).parent

def workload(seed=42):
    rng = random.Random(seed)
    trace = []
    # Exact phase boundaries; each half-open phase starts with an arrival.
    for beginning, ending, rate in [(0, 15, Fraction(4, 5)),
                                    (15, 30, Fraction(12, 5)),
                                    (30, 60, Fraction(4, 5))]:
        t = Fraction(beginning)
        while t < ending:
            service = 2.05 if rng.random() < .25 else .25
            trace.append(dict(id=len(trace), arrival=float(t), service=service,
                              kind='long' if service == 2.05 else 'short'))
            t += 1 / rate
    return trace

def simulate(trace, limit=None):
    accepted, rows = [], []
    available = 0.
    for request in trace:
        arrival = request['arrival']
        waiting = sum(r['start'] > arrival for r in accepted)
        row = dict(request, status='rejected', start='', end='', wait='', latency='')
        if limit is None or available <= arrival or waiting < limit:
            start = max(arrival, available)
            available = start + request['service']
            row.update(status='completed', start=start, end=available,
                       wait=start-arrival, latency=available-arrival)
            accepted.append(row)
        rows.append(row)
    return rows

def queue_series(rows):
    done = [r for r in rows if r['status'] == 'completed']
    events = sorted({0., 15., 30., 60.} | {r[k] for r in done for k in ('arrival', 'start', 'end')})
    return [(t, sum(r['arrival'] <= t < r['start'] for r in done)) for t in events]

def summarize(rows):
    done = [r for r in rows if r['status'] == 'completed']
    def percentile(key):
        values = sorted(r[key] for r in done)
        return round(values[math.ceil(.95 * len(values))-1], 3) if values else None
    return dict(offered=len(rows), completed=len(done), rejected=len(rows)-len(done),
                max_waiting=max(d for _, d in queue_series(rows)),
                p95_wait_s=percentile('wait'), p95_latency_s=percentile('latency'))

def check(trace, rows, limit):
    assert len(rows) == len(trace)
    assert [(r['id'], r['arrival'], r['service']) for r in rows] == [(r['id'], r['arrival'], r['service']) for r in trace]
    done = [r for r in rows if r['status'] == 'completed']
    assert all(r['arrival'] <= r['start'] < r['end'] for r in done)
    assert all(a['end'] <= b['start'] + 1e-9 for a, b in zip(done, done[1:]))
    assert all(abs(r['latency'] - r['wait'] - r['service']) < 1e-9 for r in done)
    if limit is not None:
        assert max(d for _, d in queue_series(rows)) <= limit

if __name__ == '__main__':
    # Boundary checks: a busy worker with zero waiting spaces rejects;
    # a completion exactly at arrival frees capacity.
    tiny = [dict(id=i, arrival=t, service=1., kind='test') for i,t in enumerate([0., .5, 1.])]
    assert [r['status'] for r in simulate(tiny, 0)] == ['completed', 'rejected', 'completed']
    full = [dict(id=i, arrival=0., service=1., kind='test') for i in range(7)]
    assert [r['status'] for r in simulate(full, 5)] == ['completed'] * 6 + ['rejected']
    trace = workload()
    assert len(trace) == 72
    assert sum(15 <= r['arrival'] < 30 for r in trace) == 36
    results = {}
    all_rows = {}
    for name, limit in [('baseline', None), ('cap5', 5)]:
        rows = simulate(trace, limit)
        check(trace, rows, limit)
        all_rows[name] = rows
        results[name] = summarize(rows)
        with (OUT / f'{name}.csv').open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
    # Check invariants across multiple random workloads; this is not performance evidence.
    for seed in range(20):
        for limit in (None, 5):
            check(workload(seed), simulate(workload(seed), limit), limit)
    series = {name:queue_series(rows) for name,rows in all_rows.items()}
    max_y = max(d for points in series.values() for _,d in points)
    max_x = max(t for points in series.values() for t,_ in points)
    x = lambda t: 65 + 790*t/max_x
    y = lambda d: 255 - 180*d/max_y
    lines = []
    for name, color in [('baseline', '#2563eb'), ('cap5', '#dc2626')]:
        points, previous = [], 0
        for t,depth in series[name]:
            points.extend([f'{x(t)},{y(previous)}', f'{x(t)},{y(depth)}']); previous = depth
        lines.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="2"/>')
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="330" viewBox="0 0 900 330">
<rect width="900" height="330" fill="#f8fafc"/>
<g font-family="sans-serif" fill="#0f172a"><text x="65" y="28" font-size="20">Lab 02: identical traffic, different admission (simulation)</text>
<text x="65" y="49" fill="#2563eb">Blue: baseline</text><text x="245" y="49" fill="#dc2626">Red: five waiting spaces</text>
<rect x="{x(15)}" y="65" width="{x(30)-x(15)}" height="190" fill="#ffedd5"/>
<path d="M65 65 V255 H855" fill="none" stroke="#64748b"/>
{''.join(lines)}
{''.join(f'<text x="25" y="{y(d)+4}">{d}</text>' for d in sorted({0,5,max_y}))}
{''.join(f'<text x="{x(t)-5}" y="278">{t}</text>' for t in (0,15,30,45,60))}
<text x="65" y="310">Waiting requests (vertical); simulated seconds (horizontal). Orange: burst.</text></g></svg>'''
    (OUT/'comparison.svg').write_text(svg)
    (OUT/'summary.json').write_text(json.dumps(results, indent=2)+'\n')
    print(json.dumps(results, indent=2))
