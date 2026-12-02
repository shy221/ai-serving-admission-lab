import unittest

from admission_lab.burst_gpu import metric, percentile


class BurstGpuAccountingTests(unittest.TestCase):
    def test_missing_metrics_are_not_idle(self):
        text = '# gauge\nvllm:num_requests_running{model="a"} 2\n' \
               'vllm:num_requests_running{model="b"} 3\n' \
               'vllm:num_requests_running_total 100\n' \
               'vllm:num_requests_waiting 0\n'
        self.assertEqual(metric(text,'vllm:num_requests_running'),5)
        self.assertEqual(metric(text,'vllm:num_requests_waiting'),0)
        self.assertIsNone(metric(text,'vllm:missing'))

    def test_p95_is_nearest_rank_and_empty_is_unknown(self):
        self.assertEqual(percentile(list(range(1,101)),.95),95)
        self.assertIsNone(percentile([],.95))


if __name__ == '__main__':
    unittest.main()
