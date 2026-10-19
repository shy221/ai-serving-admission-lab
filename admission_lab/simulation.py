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
