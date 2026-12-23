"""Loopback protocol tests. No radio, camera, SSH or inference service."""
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.client import HTTPConnection
from unittest import TestCase,main
from unittest.mock import patch
import base64,json,os,threading,time
import transport as t

class Echo(BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.bodies.append(self.rfile.read(int(self.headers['Content-Length'])))
        body=json.dumps(dict(model=t.MODEL,choices=[{}])).encode()
        self.send_response(200);self.send_header('Content-Length',str(len(body)))
        self.end_headers();self.wfile.write(body)
    def log_message(self,*args):pass

class Bare(t.Request):
    def handle_one_request(self):
        if not hasattr(self,'frames'):self.frames={}
        BaseHTTPRequestHandler.handle_one_request(self)

class Protocol(TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        def serve(handler):
            s=self.stack.enter_context(ThreadingHTTPServer(('127.0.0.1',0),handler))
            s.edge=True;s.dev='test'
            threading.Thread(target=s.serve_forever,kwargs={'poll_interval':.02},daemon=True).start()
            self.stack.callback(s.shutdown)
            return s
        self.backend=serve(Echo);self.backend.bodies=[]
        self.edge=serve(Bare)
        self.front=serve(t.Request)
        self.front.edge=False
        self.front.ue='127.0.0.1'
        self.front.air=t.AirLink(self.front,True)
        self.stack.callback(self.front.air.conn.close)
        self.route=self.stack.enter_context(patch.object(t,'route',return_value=('test','127.0.0.1')))
        self.stack.enter_context(patch.object(t,'VLLM_PORT',self.backend.server_port))
        self.rows=[]
        self.stack.enter_context(patch.object(t,'log',side_effect=lambda side,**kw:self.rows.append((side,kw))))
        def connect(conn):
            conn.prior.clear()
            conn.sock=t.socket.create_connection(('127.0.0.1',self.edge.server_port),timeout=2)
        self.stack.enter_context(patch.object(t.AirConnection,'connect',connect))
    def post(self,frames):
        body=json.dumps(dict(model=t.MODEL,content=['data:image/jpeg;base64,'+base64.b64encode(x).decode()
                        for x in frames],prompt='蓝色物体'),ensure_ascii=False).encode()
        c=HTTPConnection('127.0.0.1',self.front.server_port,timeout=3)
        try:
            c.request('POST',t.CALL,body=body,headers={'Authorization':'Bearer test'})
            res=c.getresponse();res.read()
            if res.status==200:self.assertEqual(body,self.backend.bodies[-1])
            return res.status
        finally:c.close()
    def test_history_and_reset(self):
        a,b,c,d=[os.urandom(3200) for _ in range(4)]
        for frames in ([a,b],[a,b,c,d],[c,d]):
            self.assertEqual(self.post(frames),200)
        self.front.air.conn.close()
        self.assertEqual(self.post([c,d]),200)
        self.assertEqual(len(self.backend.bodies),4)
        for which in ('ue','edge'):
            rows=[r for s,r in self.rows if s==which]
            self.assertEqual([r['hits'] for r in rows],[0,2,2,0])
            self.assertLess(rows[2]['wire_up'],rows[2]['up']//20)
        self.assertEqual([r['reused'] for s,r in self.rows if s=='ue'],[False,True,True,False])
    def test_health_error_origin(self):
        for outcome,expected in [(TimeoutError(), 'timeout'),(OSError(), 'transport'),((502,b'{}'),'edge')]:
            c=HTTPConnection('127.0.0.1',self.front.server_port,timeout=2)
            try:
                with patch.object(self.front.air,'call',side_effect=[outcome]):
                    c.request('GET','/v1/models')
                    r=c.getresponse()
                    r.read()
                    self.assertEqual(r.status,502)
                    self.assertEqual(r.getheader('X-RUA-Probe'),expected)
            finally:c.close()
    def test_route_lost(self):
        self.assertEqual(self.post([os.urandom(1200)]),200)
        self.route.return_value=('wlan0','127.0.0.1')
        self.assertEqual(self.post([os.urandom(100)]),502)
        self.assertEqual(len(self.backend.bodies),1)
        self.assertIsNone(self.front.air.conn.sock)
    def test_legacy(self):
        self.front.air.optimized=False
        for _ in range(2):
            self.assertEqual(self.post([os.urandom(1000)]),200)
        self.assertEqual(len(self.backend.bodies),2)
        self.assertTrue(all(x['wire_up']==x['up'] for side,x in self.rows))
    def test_busy_probe_and_expired_decision(self):
        link=self.front.air
        with link.lock:
            with self.assertRaises(TimeoutError):
                link.call('GET','/v1/models',None,{},{},time.monotonic())
        with self.assertRaises(TimeoutError):
            link.call('POST',t.CALL,b'{}',{},{},time.monotonic()-16)
        self.assertFalse(self.route.called)
    def test_closed(self):
        self.front.air.close()
        self.assertEqual(self.post([os.urandom(480)]),502)
        self.assertFalse(self.backend.bodies)
        self.assertFalse(self.route.called)
    def test_io_timeout_clears_link(self):
        link=self.front.air
        with patch.object(t,'PROBE_SECONDS',.15),patch.object(t,'read_reply',side_effect=lambda *args:(200,link.conn.sock.recv(10))):
            with self.assertRaises((OSError,TimeoutError)):
                link.call('GET','/v1/models',None,{'X-RUA-Request':'0'*24},{},time.monotonic())
        self.assertIsNone(link.conn.sock)
        self.assertEqual(self.post([os.urandom(1200)]),200)
        self.assertFalse(next(r for k,r in self.rows if k=='ue')['reused'])

if __name__=='__main__':main()
