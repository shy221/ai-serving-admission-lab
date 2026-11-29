"""Inspect a pinned BurstGPT CSV and prepare auditable, disjoint replay windows.

This module does not execute inference or infer business priorities. Only
timestamps are rebased; lengths are never clipped. Context filtering is explicit.
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
from urllib.request import urlopen


FIELDS = ['Timestamp', 'Model', 'Request tokens', 'Response tokens',
          'Total tokens', 'Log Type']
SOURCE_COMMIT = 'd895a53bb7b8ec137d0d2fe203b335835a78c10a'
SOURCE_SHA256 = '46fc9480ef0b748ecb2b51d512ff08c196b031782cbe6f78e28044d768e86d5a'


def download_source(destination):
    """Explicit network opt-in; validate bytes before creating the source file."""
    destination = Path(destination)
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest() != SOURCE_SHA256:
            raise ValueError('existing source does not match the pinned hash')
        return
    url = 'https://raw.githubusercontent.com/HPMLL/BurstGPT/%s/data/BurstGPT_1.csv' % SOURCE_COMMIT
    with urlopen(url, timeout=90) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != SOURCE_SHA256:
        raise ValueError('download does not match the pinned hash')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('xb') as handle:
        handle.write(data)


def records(path):
    with Path(path).open(newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        if not set(FIELDS).issubset(reader.fieldnames or []):
            raise ValueError('missing BurstGPT columns')
        previous = -1.0
        for line, row in enumerate(reader, 2):
            try:
                stamp = float(row['Timestamp'])
                counts = [int(row[k]) for k in FIELDS[2:5]]
            except (TypeError, ValueError) as exc:
                raise ValueError('invalid numeric row at line %d' % line) from exc
            if not math.isfinite(stamp) or stamp < 0 or min(counts) < 0:
                raise ValueError('negative/nonfinite row at line %d' % line)
            if counts[0] + counts[1] != counts[2]:
                raise ValueError('token total mismatch at line %d' % line)
            if stamp < previous:
                raise ValueError('timestamps out of order at line %d' % line)
            previous = stamp
            yield dict(source_line=line, timestamp=stamp, model=row['Model'],
                       input_tokens=counts[0], output_tokens=counts[1],
                       total_tokens=counts[2], log_type=row['Log Type'])


def quantiles(histogram):
    count = sum(histogram.values())
    result = {}
    for label, fraction in [('p50', .5), ('p90', .9), ('p95', .95),
                            ('p99', .99), ('max', 1.)]:
        cumulative = 0
        for value, frequency in sorted(histogram.items()):
            cumulative += frequency
            if cumulative >= math.ceil(count * fraction):
                result[label] = value
                break
    return result


def in_cohort(row, model, log_type):
    return row['model'] == model and row['log_type'] == log_type


def prepare(source, out, window_s=300, model='ChatGPT', log_type='API log',
            token_budget=4000, max_output=1024):
    if window_s <= 0 or token_budget <= 0 or max_output <= 0:
        raise ValueError('positive window and token budget required')
    source, out = Path(source), Path(out)
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a new empty output directory')
    out.mkdir(parents=True, exist_ok=True)
    models, logs, failures = Counter(), Counter(), Counter()
    inputs, outputs = Counter(), Counter()
    bins = defaultdict(lambda: dict(requests=0, failures=0, zero_input=0,
                                  eligible=0, context_excluded=0, output_excluded=0,
                                  input_tokens=0, output_tokens=0,
                                  seconds=Counter()))
    count = cohort_count = 0
    first = last = None
    for row in records(source):
        count += 1
        first = row['timestamp'] if first is None else first
        last = row['timestamp']
        models[row['model']] += 1
        logs[row['log_type']] += 1
        inputs[row['input_tokens']] += 1
        outputs[row['output_tokens']] += 1
        if row['output_tokens'] == 0:
            failures[row['model']] += 1
        if not in_cohort(row, model, log_type):
            continue
        cohort_count += 1
        b = bins[int(row['timestamp'] // window_s)]
        b['requests'] += 1
        if row['output_tokens'] == 0:
            b['failures'] += 1
        elif row['input_tokens'] == 0:
            b['zero_input'] += 1
        elif row['output_tokens'] > max_output:
            b['output_excluded'] += 1
        elif row['total_tokens'] > token_budget:
            b['context_excluded'] += 1
        else:
            b['eligible'] += 1
            b['input_tokens'] += row['input_tokens']
            b['output_tokens'] += row['output_tokens']
            b['seconds'][int(row['timestamp'])] += 1
    if not count or not bins:
        raise ValueError('empty source or selected cohort')
    # Complete bins only: no shortened final window or train/test boundary overlap.
    complete_end = int(last // window_s)
    split = math.floor(complete_end * .7)
    candidates = {'development': [], 'heldout': []}
    all_windows = []
    for index in range(complete_end):
        b = bins.get(index, dict(requests=0, failures=0, zero_input=0,
                                eligible=0, context_excluded=0, output_excluded=0,
                                input_tokens=0, output_tokens=0, seconds=Counter()))
        w = dict(window_id=index, start_s=index*window_s,
                 end_s=(index+1)*window_s,
                 partition='development' if index < split else 'heldout',
                 **{k: v for k, v in b.items() if k != 'seconds'},
                 peak_1s_requests=max(b['seconds'].values(), default=0),
                 eligible_rps=b['eligible']/window_s)
        assert sum(w[k] for k in ('failures', 'zero_input', 'output_excluded', 'context_excluded', 'eligible')) == w['requests']
        all_windows.append(w)
        if w['eligible']:
            candidates[w['partition']].append(w)
    selected = []
    for partition, windows in candidates.items():
        ranked = sorted(windows, key=lambda w: (w['eligible'], w['window_id']))
        if len(ranked) < 3:
            raise ValueError('need at least three active full windows per partition')
        used = set()
        for label, fraction in [('quiet', .25), ('typical', .5), ('busy', .95)]:
            target = math.ceil(len(ranked)*fraction)-1
            nearest = min((i for i in range(len(ranked)) if i not in used),
                          key=lambda i: (abs(i-target), i))
            used.add(nearest)
            selected.append(dict(ranked[nearest], label=label,
                                 selection='nearest-rank eligible request count among active full windows',
                                 requested_quantile=fraction))
    by_id = {w['window_id']: w for w in selected}
    selected_rows = defaultdict(list)
    for row in records(source):
        index = int(row['timestamp']//window_s)
        if index in by_id and in_cohort(row, model, log_type):
            selected_rows[index].append(row)
    for w in selected:
        name = w['partition']+'-'+w['label']
        rows = selected_rows[w['window_id']]
        # Sidecars include every cohort row in the window, including exclusions.
        enriched = []
        with (out/(name+'.csv')).open('w', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            for row in rows:
                reason = ('historical_zero_output' if row['output_tokens'] == 0 else
                          'zero_input' if row['input_tokens'] == 0 else
                          'output_limit' if row['output_tokens'] > max_output else
                          'context_budget' if row['total_tokens'] > token_budget else None)
                enriched.append(dict(row, replay_exclusion=reason,
                                     relative_arrival_s=row['timestamp']-w['start_s']))
                if reason is None:
                    writer.writerow(dict(zip(FIELDS, [row['timestamp']-w['start_s'],
                        row['model'], row['input_tokens'], row['output_tokens'],
                        row['total_tokens'], row['log_type']])))
        (out/(name+'-rows.json')).write_text(json.dumps(enriched, indent=2)+'\n')
        w['replay_file'] = name+'.csv'
        w['sha256'] = hashlib.sha256((out/w['replay_file']).read_bytes()).hexdigest()
    report = dict(source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                  source_rows=count, first_timestamp_s=first, last_timestamp_s=last,
                  models=dict(models), log_types=dict(logs), zero_output_by_model=dict(failures),
                  input_tokens=quantiles(inputs), output_tokens=quantiles(outputs),
                  cohort=dict(model=model, log_type=log_type, rows=cohort_count),
                  window_s=window_s, split_timestamp_s=split*window_s,
                  context_token_budget=token_budget, source_tokenizer='not supplied',
                  max_output_tokens=max_output,
                  window_selection='data characteristics only; no serving results used',
                  inference_executed=False, selected=selected)
    (out/'inspection.json').write_text(json.dumps(report, indent=2)+'\n')
    with (out/'windows.csv').open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(all_windows[0]))
        writer.writeheader(); writer.writerows(all_windows)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--download', action='store_true', help='download pinned public source if absent')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--window-s', type=int, default=300)
    parser.add_argument('--model', default='ChatGPT')
    parser.add_argument('--log-type', default='API log')
    parser.add_argument('--token-budget', type=int, default=4000)
    parser.add_argument('--max-output', type=int, default=1024)
    args = parser.parse_args()
    if args.download:
        download_source(args.source)
    report = prepare(args.source, args.out, args.window_s, args.model,
                     args.log_type, args.token_budget, args.max_output)
    print(json.dumps(report, indent=2))
