import tempfile
import threading
import unittest
from pathlib import Path
import json
from admission_lab.gpu_policies import run
from fixture_backend import fixture


class GpuProtocolTests(unittest.TestCase):
    def test_full_protocol_is_explicitly_fixture_and_reuses_trace(self):
        backend=fixture(.001)
        thread=threading.Thread(target=backend.serve_forever);thread.start()
        try:
            with tempfile.TemporaryDirectory() as temp:
                out=Path(temp)/'run'
                summaries=run('http://127.0.0.1:%d'%backend.server_port,
                              'thesis-model',out,requests=8,repeats=1,scale=.001,fixture=True)
                self.assertEqual(len(summaries),4)
                self.assertEqual(len({r['workload_sha256'] for r in summaries}),1)
                self.assertTrue(json.loads((out/'finished.json').read_text())['all_gateways_drained'])
                self.assertEqual(json.loads((out/'config.json').read_text())['execution'],'http-fixture')
                for file in [out/f'0-{policy}.json' for policy in ('fifo','priority','aging','deadline')]:
                    data=json.loads(file.read_text())
                    self.assertEqual(len(data['requests']),8)
                    self.assertTrue(all(r['usage']['completion_tokens']==2 for r in data['requests']))
                    self.assertTrue(all(r['status']=='completed' for r in data['requests']))
                with self.assertRaises(ValueError):
                    run('http://unused','thesis-model',out,fixture=True)
        finally:
            backend.shutdown();backend.server_close();thread.join()

if __name__=='__main__':unittest.main()
