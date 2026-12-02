"""Protocol fixture, deliberately not an AI model or performance substitute."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import time


def fixture(delay=.02):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_GET(self):
            data=json.dumps({'data':[{'id':'thesis-model'}]}).encode()
            self.send_response(200);self.end_headers();self.wfile.write(data)
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            self.server.calls.append(body)
            self.server.observations.append(dict(body=body,
                correlation_id=self.headers.get('X-Correlation-ID'),
                received_monotonic=time.monotonic()))
            prompt=body['messages'][0]['content']
            if prompt=='fail':
                self.send_response(500);self.end_headers();return
            time.sleep(delay)
            self.send_response(200)
            self.send_header('Content-Type','text/event-stream' if body['stream'] else 'application/json')
            self.end_headers()
            if body['stream']:
                for text in ['fixture ', 'response']:
                    data=json.dumps({'id':'fixture','object':'chat.completion.chunk',
                        'created':0,'model':'thesis-model',
                        'choices':[{'index':0,'delta':{'content':text},'finish_reason':None}]})
                    self.wfile.write(('data: '+data+'\n\n').encode());self.wfile.flush()
                    time.sleep(delay)
                if body.get('stream_options',{}).get('include_usage'):
                    usage={'prompt_tokens':7,'completion_tokens':2,'total_tokens':9}
                    self.wfile.write(('data: '+json.dumps({'id':'fixture',
                        'object':'chat.completion.chunk','created':0,'model':'thesis-model',
                        'choices':[], 'usage':usage})+'\n\n').encode())
                    self.wfile.flush()
                if prompt!='truncate':
                    self.wfile.write(b'data: [DONE]\n\n');self.wfile.flush()
            else:
                self.wfile.write(json.dumps({'choices':[{'message':{'content':'fixture response'}}]}).encode())
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    server.calls=[]
    server.observations=[]
    return server
