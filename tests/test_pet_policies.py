from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time
import unittest
from admission_lab.gateway import Admission, make_gateway
from admission_lab.pet_workload import workload, fingerprint, prompt
from admission_lab.pet_experiment import simulate, summarize
from admission_lab.policies import rank
from admission_lab.prompt_load import send
from fixture_backend import fixture


def wait_for(predicate):
    end=time.monotonic()+2
    while not predicate() and time.monotonic()<end:
        time.sleep(.001)
    if not predicate():
        raise AssertionError('condition not reached')


class PolicyTests(unittest.TestCase):
    def dispatch_order(self,policy,age=False):
        gate=Admission(1,3,policy,.02)
        gate.acquire(1)
        result=[]
        def run(cls):
            status=gate.acquire(2,cls)
            if status=='accepted':
                result.append(cls); gate.release()
            return status
        with ThreadPoolExecutor() as pool:
            bg=pool.submit(run,'routine')
            wait_for(lambda:gate.snapshot()['waiting']==1)
            if age:
                time.sleep(.06)
            customer=pool.submit(run,'customer')
            wait_for(lambda:gate.snapshot()['waiting']==2)
            gate.release()
            self.assertEqual(bg.result(),'accepted')
            self.assertEqual(customer.result(),'accepted')
        return result

    def test_strict_priority_overtakes_waiting_routine(self):
        self.assertEqual(self.dispatch_order('priority'),['customer','routine'])

    def test_aging_restores_old_routine_progress(self):
        self.assertEqual(self.dispatch_order('aging',True),['routine','customer'])

    def test_fifo_ignores_classes(self):
        self.assertEqual(self.dispatch_order('fifo'),['routine','customer'])

    def test_invalid_policy_and_class(self):
        with self.assertRaises(ValueError):Admission(policy='unknown')
        with self.assertRaises(ValueError):Admission(aging_interval=float('nan'))
        with self.assertRaises(ValueError):Admission().acquire(1,'vip')

    def test_aging_is_not_a_hard_wait_guarantee(self):
        old=dict(service_class='routine',arrival=0,sequence=0)
        new=dict(service_class='customer',arrival=901,sequence=1)
        self.assertLess(rank(old,901,'aging',450),rank(new,901,'aging',450))


class WorkloadTests(unittest.TestCase):
    def test_deterministic_trace_and_independent_dimensions(self):
        trace=workload(0)
        self.assertEqual(fingerprint(trace),fingerprint(workload(0)))
        self.assertNotEqual(fingerprint(trace),fingerprint(workload(1)))
        for cls in ('customer','staff','routine'):
            self.assertEqual({(r['input_size'],r['output_size']) for r in trace if r['service_class']==cls},
                             {('short','short'),('short','long'),('long','short'),('long','long')})
        self.assertIn('Fictional',prompt('customer','long','short',0))

    def test_nonpreemption_and_policy_difference(self):
        trace=[dict(id=i,sequence=i,arrival=t,service=1.,prefill=.1,service_class=c,
                    completion_deadline=None) for i,(t,c) in enumerate([(0,'routine'),(.1,'routine'),(.2,'customer')])]
        fifo=simulate(trace,'fifo',concurrency=1)
        priority=simulate(trace,'priority',concurrency=1)
        self.assertEqual(priority[0]['end'],1.)
        self.assertLess(priority[2]['start'],priority[1]['start'])
        self.assertGreater(fifo[2]['start'],fifo[1]['start'])

    def test_accounting_and_rejection_for_each_policy(self):
        for policy in ('fifo','priority','aging'):
            trace=workload(0)
            rows=simulate(trace,policy,queue_limit=8)
            summary=summarize(rows)
            self.assertEqual(sum(v['offered'] for v in summary.values()),len(trace))
            for v in summary.values():
                self.assertEqual(v['completed']+v['rejected'],v['offered'])


class GatewayMetadataTests(unittest.TestCase):
    def test_class_is_logged_but_not_sent_to_model(self):
        backend=fixture(.001)
        bt=threading.Thread(target=backend.serve_forever);bt.start()
        gateway=make_gateway('http://127.0.0.1:%d'%backend.server_port,'thesis-model',policy='priority')
        gt=threading.Thread(target=gateway.serve_forever);gt.start()
        try:
            result=send('http://127.0.0.1:%d'%gateway.server_port,'thesis-model','hello',service_class='routine')
            self.assertEqual(result['status'],'completed')
            self.assertNotIn('service_class',backend.calls[0])
            invalid=send('http://127.0.0.1:%d'%gateway.server_port,'thesis-model','hello',service_class='vip')
            self.assertEqual(invalid['http_status'],400)
        finally:
            for server,thread in [(gateway,gt),(backend,bt)]:
                server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
