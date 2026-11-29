import csv
import json
from pathlib import Path
import tempfile
import unittest

from admission_lab.burst_trace import FIELDS, prepare, records


class BurstTraceTests(unittest.TestCase):
    def write(self, path, rows):
        with path.open('w', newline='') as handle:
            writer = csv.writer(handle); writer.writerow(FIELDS); writer.writerows(rows)

    def test_rebased_windows_preserve_rows_and_account_for_exclusions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = root/'source.csv'
            rows = []
            for i in range(20):
                for j in range(i % 4 + 1):
                    rows.append([i*10+2, 'ChatGPT', 8, 2, 10, 'API log'])
                rows.extend([[i*10+3, 'ChatGPT', 8, 0, 8, 'API log'],
                             [i*10+4, 'ChatGPT', 80, 2, 82, 'API log'],
                             [i*10+4, 'ChatGPT', 8, 6, 14, 'API log'],
                             [i*10+5, 'GPT-4', 8, 2, 10, 'API log']])
            self.write(source, rows)
            report = prepare(source, root/'out', window_s=10, token_budget=20, max_output=5)
            selected = report['selected']
            self.assertEqual(len(selected), 6)
            self.assertEqual(len({w['window_id'] for w in selected}), 6)
            for w in selected:
                self.assertEqual(w['requests'], w['eligible']+w['failures']+w['context_excluded']+w['output_excluded'])
                with (root/'out'/w['replay_file']).open() as handle:
                    replay = list(csv.DictReader(handle))
                self.assertEqual(len(replay), w['eligible'])
                self.assertTrue(all(float(r['Timestamp']) == 2 for r in replay))
                self.assertTrue(all(int(r['Request tokens']) == 8 for r in replay))
                self.assertEqual(w['partition']=='development', w['end_s']<=report['split_timestamp_s'])
                sidecar = json.loads((root/'out'/w['replay_file'].replace('.csv','-rows.json')).read_text())
                self.assertEqual(len(sidecar), w['requests'])
            with self.assertRaises(ValueError):
                prepare(source, root/'out')

    def test_invalid_trace_is_rejected_instead_of_silently_repaired(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'trace.csv'
            cases = [
                [[0, 'ChatGPT', 8, 2, 11, 'API log']],
                [[float('nan'), 'ChatGPT', 8, 2, 10, 'API log']],
                [[2, 'ChatGPT', 8, 2, 10, 'API log'], [1, 'ChatGPT', 8, 2, 10, 'API log']],
                [[0, 'ChatGPT', -1, 2, 1, 'API log']],
            ]
            for rows in cases:
                with self.subTest(rows=rows):
                    self.write(path, rows)
                    with self.assertRaises(ValueError):
                        list(records(path))


if __name__ == '__main__':
    unittest.main()
