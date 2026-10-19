"""Compare queue limits on the same seed-42 workload, with a 3-second deadline."""
import csv
from pathlib import Path
from run import workload, simulate, check, summarize

OUT = Path(__file__).parent / 'sweep'
DEADLINE = 3.0

def score(rows, limit):
    timely = sum(r['status'] == 'completed' and r['latency'] <= DEADLINE for r in rows)
    late = sum(r['status'] == 'completed' and r['latency'] > DEADLINE for r in rows)
    rejected = sum(r['status'] == 'rejected' for r in rows)
    assert timely + late + rejected == len(rows)
    return dict(limit='unlimited' if limit is None else limit, offered=len(rows),
                timely=timely, late=late, rejected=rejected,
                timely_percent=round(100*timely/len(rows), 2),
                p95_wait_s=summarize(rows)['p95_wait_s'])

if __name__ == '__main__':
    OUT.mkdir(exist_ok=True)
    trace = workload(42)
    results = []
    for limit in [1, 2, 3, 5, 10, None]:
        rows = simulate(trace, limit)
        check(trace, rows, limit)
        result = score(rows, limit)
        results.append(result)
        with (OUT / f'cap-{result["limit"]}.csv').open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
    with (OUT/'summary.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]))
        writer.writeheader(); writer.writerows(results)
    for result in results:
        print(result)
