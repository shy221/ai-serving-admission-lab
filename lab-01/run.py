"""Local discrete-event queue simulation. No dependencies or cloud resources."""
import csv
import math
import random
from pathlib import Path

out = Path(__file__).parent
rng = random.Random(42)
rows = []
t = available = 0.0
while t < 60:
    rate = 1.2 if 15 <= t < 30 else 0.8
    service, kind = (2.05, 'long') if rng.random() < .25 else (.25, 'short')
    start = max(t, available)
    available = start + service
    rows.append(dict(id=len(rows), kind=kind, arrival=t, start=start,
                     end=available, service=service, wait=start-t, latency=available-t))
    t += 1 / rate

# Verify lifecycle, serial execution, and complete accounting.
assert all(r['arrival'] <= r['start'] < r['end'] for r in rows)
assert all(a['end'] <= b['start'] for a, b in zip(rows, rows[1:]))
assert all(abs(r['latency'] - r['wait'] - r['service']) < 1e-9 for r in rows)
with (out / 'requests.csv').open('w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)

def p95(key):
    values = sorted(r[key] for r in rows)
    return values[math.ceil(.95 * len(values)) - 1]

# Plot the actual number waiting, excluding the request currently executing.
events = sorted({0., 15., 30., 60., available} |
                {r[k] for r in rows for k in ('arrival', 'start', 'end')})
depths = [(t, sum(r['arrival'] <= t < r['start'] for r in rows)) for t in events]
max_depth = max(d for _, d in depths)
width, height = 900, 320
x = lambda t: 65 + 790*t/max(60, available)
y = lambda d: 255 - 190*d/max(1, max_depth)
points = []
previous = 0
for t, depth in depths:
    points.extend([f'{x(t):.2f},{y(previous):.2f}', f'{x(t):.2f},{y(depth):.2f}'])
    previous = depth
svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="320" viewBox="0 0 900 320">
<rect width="900" height="320" fill="#f8fafc"/>
<g font-family="sans-serif" fill="#0f172a">
<text x="65" y="27" font-size="20">Lab 01: queue growth and recovery (simulation)</text>
<rect x="{x(15)}" y="50" width="{x(30)-x(15)}" height="205" fill="#ffedd5"/>
<text x="{x(15)+5}" y="65" font-size="12">Traffic burst</text>
<path d="M65 50 V255 H855" stroke="#64748b" fill="none"/>
<polyline points="{' '.join(points)}" fill="none" stroke="#2563eb" stroke-width="2"/>
<text x="10" y="47" font-size="12">Waiting</text>
<text x="35" y="{y(max_depth)+4}" font-size="12">{max_depth}</text>
<text x="45" y="260" font-size="12">0</text>
{''.join(f'<text x="{x(t)-6}" y="278" font-size="12">{t}</text>' for t in (0,15,30,45,60))}
<text x="365" y="305" font-size="13">Simulated time (seconds)</text>
</g></svg>'''
(out / 'queue.svg').write_text(svg)
summary = (f'{len(rows)} requests; all completed; no rejection or expiry.\n'
           f'Max waiting queue: {max_depth}.\n'
           f'p95 queue wait: {p95("wait"):.2f}s.\n'
           f'p95 end-to-end latency: {p95("latency"):.2f}s.\n'
           f'Last completion: {available:.2f}s.\n')
(out / 'summary.txt').write_text(summary)
print(summary)
