from concurrent.futures import ThreadPoolExecutor
import threading
import time
import unittest
from admission_lab.gateway import Admission, make_gateway
from admission_lab.pet_experiment import simulate
from admission_lab.policies import rank
from admission_lab.prompt_load import send
from fixture_backend import fixture


def item(cls,arrival=0,deadline=None,seq=0):
    return dict(service_class=cls,arrival=arrival,completion_deadline=deadline,sequence=seq)


class DeadlineTests(unittest.TestCase):
    def test_only_explicit_imminent_staff_deadlines_override(self):
        customer=item('customer',arrival=1)
        for remaining in (0,30,60):
            self.assertLess(rank(item('staff',deadline=100+remaining),100,'deadline'),
                            rank(customer,100,'deadline'))
        for deadline in (None,99,161):
            self.assertGreater(rank(item('staff',deadline=deadline),100,'deadline'),
                               rank(customer,100,'deadline'))

    def test_earlier_deadline_wins_urgent_ties(self):
        later=item('staff',arrival=0,deadline=150)
        earlier=item('staff',arrival=10,deadline=130,seq=1)
        self.assertLess(rank(earlier,100,'deadline'),rank(later,100,'deadline'))

    def test_other_policies_ignore_deadlines(self):
        for policy in ('fifo','priority','aging'):
            staff=item('staff',arrival=0)
            due=item('staff',arrival=0,deadline=101)
            self.assertEqual(rank(staff,100,policy),rank(due,100,policy))

    def test_shared_gateway_orders_urgent_staff_before_customer(self):
        gate=Admission(1,3,'deadline',450,60)
        gate.acquire(1)
        order=[]
        def run(cls,deadline=None):
            result=gate.acquire(2,cls,deadline)
            if result=='accepted':order.append(cls);gate.release()
            return result
        with ThreadPoolExecutor() as pool:
            c=pool.submit(run,'customer')
            end=time.monotonic()+1
            while gate.snapshot()['waiting']!=1 and time.monotonic()<end:time.sleep(.001)
            s=pool.submit(run,'staff',time.monotonic()+30)
            while gate.snapshot()['waiting']!=2 and time.monotonic()<end:time.sleep(.001)
            self.assertEqual(gate.snapshot()['waiting'],2)
            gate.release()
            self.assertEqual(c.result(),'accepted');self.assertEqual(s.result(),'accepted')
        self.assertEqual(order,['staff','customer'])

    def test_deadline_does_not_preempt_running_job(self):
        trace=[dict(id=i,sequence=i,arrival=t,service=service,prefill=.1,
                    service_class=cls,completion_deadline=deadline)
               for i,(t,service,cls,deadline) in enumerate([(0,10,'customer',None),(1,1,'staff',5)])]
        rows=simulate(trace,'deadline',concurrency=1)
        self.assertEqual(rows[0]['end'],10)
        self.assertEqual(rows[1]['start'],10)
        self.assertGreater(rows[1]['end'],rows[1]['completion_deadline'])

    def test_deadline_window_validation(self):
        for window in (0,-1,float('inf'),float('nan')):
            with self.assertRaises(ValueError):Admission(policy='deadline',deadline_window=window)

    def test_deadline_already_passed_at_client_is_not_sent(self):
        result=send('http://not-used.invalid','thesis-model','hello',service_class='staff',deadline_at=time.monotonic()-1)
        self.assertEqual(result['status'],'expired')
        self.assertTrue(result['expired_before_send'])

    def test_http_budget_stays_out_of_model_payload(self):
        b=fixture(.001);bt=threading.Thread(target=b.serve_forever);bt.start()
        g=make_gateway('http://127.0.0.1:%d'%b.server_port,'thesis-model',policy='deadline')
        gt=threading.Thread(target=g.serve_forever);gt.start()
        try:
            base='http://127.0.0.1:%d'%g.server_port
            result=send(base,'thesis-model','hello',service_class='staff',deadline_at=time.monotonic()+10)
            self.assertEqual(result['status'],'completed')
            self.assertNotIn('deadline_after_s',b.calls[0])
            invalid=send(base,'thesis-model','hello',service_class='customer',deadline_at=time.monotonic()+10)
            self.assertEqual(invalid['http_status'],400)
        finally:
            for s,t in [(g,gt),(b,bt)]:s.shutdown();s.server_close();t.join()

if __name__=='__main__':unittest.main()
