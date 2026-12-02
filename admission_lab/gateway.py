"""Bounded FIFO/priority/aging/deadline gateway for a vLLM chat endpoint."""
import argparse
from collections import Counter, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import uuid
from .policies import CLASSES, POLICIES, rank, validate


class Admission:
    """Policy-ordered slot acquisition; queue capacity excludes active requests."""
    def __init__(self, concurrency=2, queue_limit=5, policy='fifo', aging_interval=450., deadline_window=60.):
        if concurrency < 1 or queue_limit < 0:
            raise ValueError('concurrency >= 1, queue_limit >= 0 required')
        self.concurrency, self.queue_limit = concurrency, queue_limit
        self.active = 0
        self.waiting = deque()
        self.condition = threading.Condition()
        validate(policy, aging_interval, deadline_window)
        self.policy, self.aging_interval = policy, aging_interval
        self.deadline_window = deadline_window
        self.sequence = 0

    def acquire(self, timeout, service_class='customer', deadline_at=None):
        if service_class not in CLASSES:
            raise ValueError('unknown service class')
        if deadline_at is not None and (service_class != 'staff' or not math.isfinite(deadline_at)):
            raise ValueError('finite deadline is supported only for staff')
        end = time.monotonic() + timeout
        with self.condition:
            if self.active < self.concurrency and not self.waiting:
                self.active += 1
                return 'accepted'
            if len(self.waiting) >= self.queue_limit:
                return 'rejected'
            ticket = dict(service_class=service_class, arrival=time.monotonic(),
                          sequence=self.sequence, completion_deadline=deadline_at)
            self.sequence += 1
            self.waiting.append(ticket)
            try:
                while True:
                    remaining = end - time.monotonic()
                    if remaining <= 0:
                        return 'expired'
                    now = time.monotonic()
                    selected = min(self.waiting, key=lambda item:rank(
                        item, now, self.policy, self.aging_interval, self.deadline_window))
                    if selected is ticket and self.active < self.concurrency:
                        self.waiting.remove(ticket)
                        self.active += 1
                        return 'accepted'
                    self.condition.wait(remaining)
            finally:
                if ticket in self.waiting:
                    self.waiting.remove(ticket)
                self.condition.notify_all()

    def release(self):
        with self.condition:
            self.active -= 1
            assert self.active >= 0
            self.condition.notify_all()

    def snapshot(self):
        with self.condition:
            return dict(active=self.active, waiting=len(self.waiting),
                        concurrency=self.concurrency, queue_limit=self.queue_limit,
                        policy=self.policy, aging_interval_s=self.aging_interval,
                        deadline_window_s=self.deadline_window)


class Journal:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.counts = Counter()

    def record(self, event):
        with self.lock:
            self.counts[event['outcome']] += 1
            if self.path:
                with self.path.open('a') as f:
                    f.write(json.dumps(event)+'\n')


def make_gateway(backend, model, concurrency=2, queue_limit=5,
                 queue_timeout=10., upstream_timeout=60., port=0, journal=None,
                 policy='fifo', aging_interval=450., deadline_window=60.):
    if queue_timeout <= 0 or upstream_timeout <= 0:
        raise ValueError('timeouts must be positive')
    gate = Admission(concurrency, queue_limit, policy, aging_interval, deadline_window)
    journal = journal or Journal()
    backend = backend.rstrip('/')

    def upstream_headers():
        headers = {'Content-Type': 'application/json'}
        key = os.environ.get('VLLM_API_KEY')
        if key:
            headers['Authorization'] = 'Bearer '+key
        return headers

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body, request_id=None, extra=None):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            if request_id:
                self.send_header('X-Request-ID', request_id)
            for key,value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == '/health':
                self.reply(200, {'status':'alive'})
            elif self.path == '/ready':
                try:
                    with urlopen(Request(backend+'/v1/models', headers=upstream_headers()), timeout=3) as r:
                        models=json.load(r)
                    ready=any(m.get('id') == model for m in models.get('data', []))
                    self.reply(200 if ready else 503, {'ready':ready, 'model':model})
                except (OSError, ValueError):
                    self.reply(503, {'ready':False})
            elif self.path == '/metrics':
                with journal.lock:
                    counts=dict(journal.counts)
                self.reply(200, dict(gate.snapshot(), outcomes=counts))
            else:
                self.reply(404, {'error':'not_found'})

        def do_POST(self):
            if self.path != '/v1/chat/completions':
                self.reply(404, {'error':'not_found'}); return
            request_id=uuid.uuid4().hex
            arrival=time.monotonic()
            event=dict(request_id=request_id, outcome='invalid', queue_wait_s=None,
                       upstream_s=None, model=model)
            event['client_request_id']=self.headers.get('X-Request-ID')
            event['correlation_id']=self.headers.get('X-Correlation-ID')
            acquired=False
            sent_headers=False
            upstream_start=None
            try:
                self.connection.settimeout(10)
                size=int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 65536:
                    raise ValueError('request body must be 1..65536 bytes')
                payload=json.loads(self.rfile.read(size))
                if not isinstance(payload, dict) or payload.get('model',model) != model:
                    raise ValueError('unexpected model')
                messages=payload.get('messages')
                if not isinstance(messages,list) or not messages:
                    raise ValueError('nonempty messages required')
                if any(not isinstance(m,dict) or not isinstance(m.get('content'),str)
                       or m.get('role') not in ('user','system','assistant') for m in messages):
                    raise ValueError('text messages with user/system/assistant roles required')
                tokens=payload.get('max_tokens',128)
                if type(tokens) is not int or not 1 <= tokens <= 1024:
                    raise ValueError('max_tokens must be 1..1024')
                stream=payload.get('stream',False)
                if type(stream) is not bool:
                    raise ValueError('stream must be boolean')
                ignore_eos=payload.get('ignore_eos',False)
                if type(ignore_eos) is not bool:
                    raise ValueError('ignore_eos must be boolean')
                service_class=payload.get('service_class','customer')
                if not isinstance(service_class,str) or service_class not in CLASSES:
                    raise ValueError('unknown service_class')
                event['service_class']=service_class
                event['policy']=policy
                deadline_after=payload.get('deadline_after_s')
                if deadline_after is not None and (service_class != 'staff'
                        or type(deadline_after) not in (int,float)
                        or not math.isfinite(deadline_after) or not 0 < deadline_after <= 3600):
                    raise ValueError('staff deadline_after_s must be in (0, 3600]')
                deadline_at=arrival+deadline_after if deadline_after is not None else None
                event['deadline_after_s']=deadline_after
                # Narrow POC contract; arbitrary backend parameters are not forwarded.
                body=dict(model=model,messages=messages,max_tokens=tokens,
                          stream=stream,temperature=0)
                if stream:
                    body['stream_options']={'include_usage':True}
                if ignore_eos:
                    # Opt-in trace replay control: run to the requested token cap.
                    body['ignore_eos']=True
                admitted_at=time.monotonic()
                decision=gate.acquire(queue_timeout, service_class, deadline_at)
                event['queue_wait_s']=time.monotonic()-admitted_at
                if decision != 'accepted':
                    event['outcome']=decision
                    self.reply(429 if decision=='rejected' else 504,
                               {'error':decision},request_id,
                               {'Retry-After':'1'} if decision=='rejected' else None)
                    return
                acquired=True
                event['deadline_slack_at_dispatch_s']=deadline_at-time.monotonic() if deadline_at is not None else None
                upstream_start=time.monotonic()
                request=Request(backend+'/v1/chat/completions',
                                data=json.dumps(body).encode(), headers=upstream_headers())
                with urlopen(request,timeout=upstream_timeout) as response:
                    if stream:
                        self.send_response(200)
                        self.send_header('Content-Type','text/event-stream')
                        self.send_header('Cache-Control','no-cache')
                        self.send_header('X-Request-ID',request_id)
                        self.send_header('X-Gateway-Queue-Seconds',str(event['queue_wait_s']))
                        self.end_headers(); sent_headers=True
                        done=False
                        for line in response:
                            self.wfile.write(line); self.wfile.flush()
                            if line.strip()==b'data: [DONE]':
                                done=True; break
                        if not done:
                            raise OSError('incomplete upstream stream')
                    else:
                        result=json.load(response)
                        self.reply(200,result,request_id,
                                   {'X-Gateway-Queue-Seconds':str(event['queue_wait_s'])})
                event['outcome']='completed'
            except HTTPError as exc:
                event['outcome']='upstream_error'
                if not sent_headers:
                    self.reply(exc.code if 400 <= exc.code < 500 else 502,
                               {'error':'upstream_error','upstream_status':exc.code},request_id)
            except (BrokenPipeError, ConnectionResetError):
                event['outcome']='client_disconnected'
            except (ValueError, TypeError, KeyError):
                event['outcome']='upstream_error' if acquired else 'invalid'
                if not sent_headers:
                    self.reply(502 if acquired else 400,{'error':event['outcome']},request_id)
            except (OSError, URLError):
                event['outcome']='upstream_error' if acquired else 'invalid'
                if not sent_headers:
                    self.reply(502 if acquired else 400,{'error':event['outcome']},request_id)
                else:
                    try:
                        self.wfile.write(b'data: {"error":{"message":"upstream stream failed"}}\n\n')
                        self.wfile.flush()
                    except OSError:
                        pass
            finally:
                if acquired:
                    gate.release()
                event['total_s']=time.monotonic()-arrival
                if upstream_start:
                    event['upstream_s']=time.monotonic()-upstream_start
                journal.record(event)

    class Server(ThreadingHTTPServer):
        daemon_threads=True
        request_queue_size=128
    server=Server(('127.0.0.1',port),Handler)
    server.gate=gate
    server.journal=journal
    return server


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend',default='http://127.0.0.1:8000')
    p.add_argument('--model',default='thesis-model')
    p.add_argument('--concurrency',type=int,default=2)
    p.add_argument('--queue-limit',type=int,default=5)
    p.add_argument('--queue-timeout',type=float,default=10)
    p.add_argument('--upstream-timeout',type=float,default=60)
    p.add_argument('--port',type=int,default=8080)
    p.add_argument('--events',default='results-local/gateway-events.jsonl')
    p.add_argument('--policy',choices=POLICIES,default='fifo')
    p.add_argument('--aging-interval',type=float,default=450.)
    p.add_argument('--deadline-window',type=float,default=60.)
    a=p.parse_args()
    server=make_gateway(a.backend,a.model,a.concurrency,a.queue_limit,a.queue_timeout,
                        a.upstream_timeout,a.port,Journal(a.events),a.policy,a.aging_interval,a.deadline_window)
    print('Gateway listening on http://127.0.0.1:%d'%server.server_port,flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
