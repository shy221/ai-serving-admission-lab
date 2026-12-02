"""Check that published claims remain traceable to complete offered-request records."""
import hashlib
import json
from pathlib import Path
import unittest
from admission_lab.burst_analysis import analyze

ROOT = Path(__file__).resolve().parents[1] / 'results/real-gpu-burst-2026-12-01'


class PublishedBurstEvidenceTests(unittest.TestCase):
    def test_preserved_export_integrity(self):
        for row in (ROOT/'SHA256SUMS').read_text().splitlines():
            digest, name = row.split('  ', 1)
            self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), digest, name)

    def test_all_offered_accounting_and_named_repeat(self):
        trials = analyze(ROOT)
        self.assertEqual(sum(t['offered'] for t in trials), 4885)
        self.assertEqual(sum(t['completed'] for t in trials), 4801)
        self.assertEqual(sum(t['rejections_429'] for t in trials), 84)
        for trial in trials:
            self.assertEqual(trial['completed']+trial['errors'], trial['offered'])
            self.assertEqual(sum(g['offered'] for g in trial['output_length_groups'].values()),trial['offered'])
        named = {(t['repeat'], t['route']): t for t in trials}
        self.assertEqual(named[0,'gateway-2']['timely_first_text'], 110)
        self.assertEqual(named[0,'gateway-8']['timely_first_text'], 977)
        self.assertEqual(named[1,'gateway-8']['timely_first_text'], 977)
        self.assertNotIn((1,'gateway-2'), named)
        self.assertEqual(json.loads((ROOT/'analysis.json').read_text()), trials)
