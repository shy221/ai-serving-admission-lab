import json
import threading
import time
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from admission_lab.server import Engine, make_server
from admission_lab.simulation import workload, simulate, check
from admission_lab.experiment import score


class SimulationTests(unittest.TestCase):
    def test_phase_boundaries(self):
        trace=workload(42)
        self.assertEqual([sum(a<=r['arrival']<b for r in trace) for a,b in [(0,15),(15,30),(30,60)]],[12,36,24])

    def test_limits_and_accounting(self):
        for seed in range(20):
            for limit in [0,1,2,3,5,10,None]:
                trace=workload(seed); rows=simulate(trace,limit)
                check(trace,rows,limit)
                result=score(rows,3)
                self.assertEqual(sum(result[k] for k in ['timely','late','rejected','expired','errors']),72)

    def test_completion_boundary_frees_capacity(self):
        trace=[dict(id=i,arrival=t,service=1.,kind='test') for i,t in enumerate([0.,.5,1.])]
        self.assertEqual([r['status'] for r in simulate(trace,0)],['completed','rejected','completed'])

    def test_original_result(self):
        self.assertEqual(score(simulate(workload(42),2),3)['timely'],51)


class ServerTests(unittest.TestCase):
    def test_rejection_then_expiry_without_execution(self):
        engine=Engine(limit=1,queue_timeout=.01)
        results=[]
        first=threading.Thread(target=lambda:results.append(engine.submit(.15)))
        second=threading.Thread(target=lambda:results.append(engine.submit(.01)))
        try:
            first.start()
            deadline=time.monotonic()+2
            while not engine.busy and time.monotonic()<deadline:
                time.sleep(.001)
            self.assertTrue(engine.busy)
            second.start()
            while time.monotonic()<deadline:
                with engine.condition:
                    queued=any(not j.get('reserved') for j in engine.pending)
                if queued: break
                time.sleep(.001)
            self.assertTrue(queued)
            self.assertEqual(engine.submit(.01)[0],429)
            first.join(); second.join()
            self.assertEqual(sorted(code for code,_ in results),[200,504])
        finally:
            first.join(); second.join(); engine.close()

    def test_http_contract(self):
        server=make_server()
        thread=threading.Thread(target=server.serve_forever); thread.start()
        url='http://127.0.0.1:%d'%server.server_port
        try:
            with urlopen(url+'/health') as response:
                self.assertEqual(response.code,200)
            with urlopen(Request(url+'/work',data=b'{"service_s":0.001}')) as response:
                body=json.loads(response.read())
                self.assertEqual(body['status'],'completed')
                self.assertGreaterEqual(body['latency_s'],.001)
            for value in ['NaN','-1','11']:
                with self.assertRaises(HTTPError) as exc:
                    urlopen(Request(url+'/work',data=('{"service_s":'+value+'}').encode()))
                self.assertEqual(exc.exception.code,400)
        finally:
            server.shutdown(); server.server_close(); server.engine.close(); thread.join()

if __name__=='__main__':
    unittest.main()
