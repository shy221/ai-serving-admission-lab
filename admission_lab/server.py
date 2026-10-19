"""Real HTTP gateway around one synthetic serial worker. Not model inference."""
import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import threading
import time


class Engine:
    def __init__(self, limit=5, queue_timeout=None):
        self.limit = limit
        self.queue_timeout = queue_timeout
        self.condition = threading.Condition()
        self.pending = deque()
        self.busy = False
        self.stopping = False
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    def submit(self, service):
        now = time.monotonic()
        job = dict(service=service, arrival=now, event=threading.Event())
        with self.condition:
            # Reserve the idle worker immediately; other submissions must queue.
            waiting = sum(not item.get('reserved') for item in self.pending)
            if self.busy and waiting >= self.limit:
                return 429, dict(status='rejected', wait_s=None, service_s=service)
            if not self.busy:
                self.busy = True
                job['reserved'] = True
            self.pending.append(job)
            self.condition.notify()
        job['event'].wait()
        return job['result']

    def work(self):
        while True:
            with self.condition:
                while not self.pending:
                    self.busy = False
                    if self.stopping:
                        return
                    self.condition.wait()
                job = self.pending.popleft()
            start = time.monotonic()
            wait = start-job['arrival']
            if (not job.get('reserved') and self.queue_timeout is not None
                    and wait > self.queue_timeout):
                job['result'] = (504, dict(status='expired', wait_s=wait,
                                          service_s=job['service']))
            else:
                time.sleep(job['service'])
                job['result'] = (200, dict(status='completed', wait_s=wait,
                    service_s=job['service'], latency_s=time.monotonic()-job['arrival']))
            job['event'].set()

    def close(self):
        with self.condition:
            self.stopping = True
            self.condition.notify_all()
        self.thread.join()


def make_server(limit=5, queue_timeout=None, port=0):
    engine = Engine(limit, queue_timeout)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.respond(200 if self.path == '/health' else 404,
                         {'status': 'ok' if self.path == '/health' else 'not_found'})

        def do_POST(self):
            if self.path != '/work':
                self.respond(404, {'status': 'not_found'})
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 1024:
                    raise ValueError('body size')
                service = float(json.loads(self.rfile.read(size))['service_s'])
                if not math.isfinite(service) or not 0 < service <= 10:
                    raise ValueError('service_s must be finite and in (0, 10]')
            except (ValueError, TypeError, KeyError):
                self.respond(400, {'status': 'invalid_request'})
                return
            self.respond(*engine.submit(service))

    class Server(ThreadingHTTPServer):
        request_queue_size = 128
        daemon_threads = True

    server = Server(('127.0.0.1', port), Handler)
    server.engine = engine
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=5)
    parser.add_argument('--queue-timeout', type=float)
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    if args.limit < 0 or (args.queue_timeout is not None and args.queue_timeout <= 0):
        parser.error('limit must be nonnegative; timeout must be positive')
    server = make_server(args.limit, args.queue_timeout, args.port)
    print('Synthetic HTTP worker at http://127.0.0.1:%s' % server.server_port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.engine.close()
