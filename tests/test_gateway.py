from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time
import unittest
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from admission_lab.gateway import Admission,make_gateway
from admission_lab.prompt_load import send
from fixture_backend import fixture


class AdmissionTests(unittest.TestCase):
    def test_full_expiry_and_release(self):
        gate=Admission(1,1)
        self.assertEqual(gate.acquire(1),'accepted')
        with ThreadPoolExecutor() as pool:
            waiting=pool.submit(gate.acquire,.1)
            end=time.monotonic()+1
            while gate.snapshot()['waiting']!=1 and time.monotonic()<end: time.sleep(.001)
            self.assertEqual(gate.acquire(1),'rejected')
            self.assertEqual(waiting.result(),'expired')
        self.assertEqual(gate.snapshot()['waiting'],0)
        gate.release()
        self.assertEqual(gate.acquire(1),'accepted');gate.release()

    def test_fifo_order(self):
        gate=Admission(1,2);gate.acquire(1)
        order=[]
        def worker(i):
            self.assertEqual(gate.acquire(2),'accepted')
            order.append(i);gate.release()
        threads=[]
        for i in range(2):
            t=threading.Thread(target=worker,args=(i,));t.start();threads.append(t)
            end=time.monotonic()+1
            while gate.snapshot()['waiting']!=i+1 and time.monotonic()<end:time.sleep(.001)
            self.assertEqual(gate.snapshot()['waiting'],i+1)
        gate.release()
        for t in threads:t.join()
        self.assertEqual(order,[0,1])


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.backend=fixture()
        self.bt=threading.Thread(target=self.backend.serve_forever);self.bt.start()
        self.gateway=make_gateway('http://127.0.0.1:%d'%self.backend.server_port,
                                  'thesis-model',1,1,.1)
        self.gt=threading.Thread(target=self.gateway.serve_forever);self.gt.start()
        self.base='http://127.0.0.1:%d'%self.gateway.server_port
    def tearDown(self):
        for server,thread in [(self.gateway,self.gt),(self.backend,self.bt)]:
            server.shutdown();server.server_close();thread.join()
    def wait_idle(self):
        end=time.monotonic()+1
        while self.gateway.gate.snapshot()['active'] and time.monotonic()<end:time.sleep(.001)
        self.assertEqual(self.gateway.gate.snapshot()['active'],0)
    def test_streaming_ready_and_metrics(self):
        with urlopen(self.base+'/ready') as r:self.assertTrue(json.load(r)['ready'])
        row=send(self.base,'thesis-model','hello')
        self.assertEqual(row['status'],'completed')
        self.assertEqual(row['text'],'fixture response')
        self.assertIsNotNone(row['ttft_s'])
        self.assertEqual(row['usage'],{'prompt_tokens':7,'completion_tokens':2,'total_tokens':9})
        self.wait_idle()
        self.assertEqual(self.backend.calls[0]['messages'][0]['content'],'hello')
        with urlopen(self.base+'/metrics') as r:self.assertEqual(json.load(r)['outcomes']['completed'],1)
    def test_json_and_validation(self):
        payload={'messages':[{'role':'user','content':'hello'}],'stream':False}
        with urlopen(Request(self.base+'/v1/chat/completions',data=json.dumps(payload).encode())) as r:
            self.assertEqual(json.load(r)['choices'][0]['message']['content'],'fixture response')
        for payload in [{'messages':[]},{'messages':[{'role':'user','content':'x'}],'stream':'yes'}]:
            with self.assertRaises(HTTPError) as exc:
                urlopen(Request(self.base+'/v1/chat/completions',data=json.dumps(payload).encode()))
            self.assertEqual(exc.exception.code,400)
    def test_trace_output_control_is_validated_and_forwarded(self):
        payload={'messages':[{'role':'user','content':'trace'}],
                 'max_tokens':17,'stream':True,'ignore_eos':True}
        with urlopen(Request(self.base+'/v1/chat/completions',data=json.dumps(payload).encode())) as response:
            response.read()
        self.assertTrue(self.backend.calls[-1]['ignore_eos'])
        self.assertEqual(self.backend.calls[-1]['max_tokens'],17)
        payload['ignore_eos']='true'
        with self.assertRaises(HTTPError) as exc:
            urlopen(Request(self.base+'/v1/chat/completions',data=json.dumps(payload).encode()))
        self.assertEqual(exc.exception.code,400)
    def test_backend_failure_releases_slot(self):
        self.assertEqual(send(self.base,'thesis-model','fail')['http_status'],502)
        self.wait_idle()
        self.assertEqual(send(self.base,'thesis-model','hello')['status'],'completed')
    def test_slot_held_during_stream(self):
        payload={'messages':[{'role':'user','content':'hello'}],'stream':True}
        with urlopen(Request(self.base+'/v1/chat/completions',data=json.dumps(payload).encode())) as response:
            self.assertTrue(response.readline().startswith(b'data:'))
            self.assertEqual(self.gateway.gate.snapshot()['active'],1)
            response.read()
        self.wait_idle()
    def test_truncated_stream_is_not_success(self):
        row=send(self.base,'thesis-model','truncate')
        self.assertEqual(row['status'],'error')
        self.assertFalse(row['done'])
        self.wait_idle()
    def test_overload_and_queue_expiry(self):
        # Hold active slot deterministically, then issue HTTP requests.
        self.gateway.gate.acquire(1)
        try:
            with ThreadPoolExecutor() as pool:
                waiting=pool.submit(send,self.base,'thesis-model','queued')
                end=time.monotonic()+1
                while self.gateway.gate.snapshot()['waiting']!=1 and time.monotonic()<end:time.sleep(.001)
                self.assertEqual(send(self.base,'thesis-model','overflow')['status'],'rejected')
                self.assertEqual(waiting.result()['status'],'expired')
        finally:self.gateway.gate.release()
        self.assertEqual(len(self.backend.calls),0)

if __name__=='__main__':unittest.main()
