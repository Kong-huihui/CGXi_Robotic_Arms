"""In-memory failures and loopback relay timing. No hardware or model calls."""
from email.message import Message
from http.client import RemoteDisconnected
from io import BytesIO
import json
import threading
from types import SimpleNamespace
from unittest import TestCase,main
from unittest.mock import Mock,patch

import transport as t
import test_link


class Failures(TestCase):
    def setUp(self):
        self.front=SimpleNamespace(edge=False,mode='5g',dev='test',ue=t.LO)
        self.link=self.front.air=t.AirLink(self.front,True)
        self.addCleanup(self.link.close)
        self.conn=self.link.conn
        self.sock=Mock()
        self.conn.connect=Mock(side_effect=lambda:setattr(self.conn,'sock',self.sock))
        self.conn.request=Mock()
        self.response=Mock(status=200,length=0)
        self.response.getheader.return_value='0'*24
        self.response.read.return_value=json.dumps(dict(model=t.MODEL,choices=[{}])).encode()
        self.conn.getresponse=Mock(return_value=self.response)

    def post(self,auth=True,success=False):
        req=object.__new__(t.Request)
        req.server=self.front
        req.command='POST'
        req.path=t.CALL
        req.headers=Message()
        if auth:req.headers['Authorization']='Bearer private-token'
        body=json.dumps(dict(model=t.MODEL,prompt='private-task')).encode()
        req.headers['Content-Length']=str(len(body))
        req.rfile=BytesIO(body)
        req.wfile=BytesIO()
        req.send_response=Mock()
        req.send_header=Mock()
        req.end_headers=Mock()
        req.send_error=Mock()
        with patch.object(t,'route',return_value=('test',t.LO)), \
             patch.object(t,'wifi_route',return_value=('test',t.LO)), \
             patch.object(t.secrets,'token_hex',return_value='0'*24), \
             patch.object(t,'log') as log:
            req.relay()
        if not auth:
            req.send_error.assert_called_once_with(401)
            log.assert_not_called()
            return
        req.send_response.assert_called_once_with(200 if success else 502)
        self.assertNotIn(t.BACKEND_HEADER,[c.args[0] for c in req.send_header.call_args_list])
        self.assertNotIn(b'private-',req.wfile.getvalue())
        self.assertNotIn('private-',repr(log.call_args))
        self.row=log.call_args.kwargs
        if success:
            self.assertEqual(req.wfile.getvalue(),self.response.read.return_value)
            return
        self.assertIsNone(self.row['backend_ms'])
        self.assertIsNone(self.row['communication_ms'])
        self.error=json.loads(req.wfile.getvalue())['error']
        self.assertEqual(self.error['type'],'transport')
        self.assertEqual(self.error['phase'],self.row['phase'])
        self.assertEqual(self.error['code'],self.row['error_code'])
        self.assertEqual(self.error['source'],self.row['error_source'])
        self.assertIsNone(self.conn.sock)
        self.assertLessEqual(self.conn.request.call_count,1)

    def test_deadline_shutdown_is_timeout_not_disconnect(self):
        # Block on the real timer. shutdown() is what wakes getresponse().
        expired=threading.Event()
        self.sock.shutdown.side_effect=lambda how:expired.set()
        def wait_for_reply():
            if not expired.wait(2):raise RuntimeError('missing deadline shutdown')
            raise RemoteDisconnected('private-exception')
        self.conn.getresponse.side_effect=wait_for_reply
        with patch.object(t,'CHAT_SECONDS',.15):
            self.post()
        self.assertTrue(expired.is_set())
        self.assertEqual(self.row['error'],'TimeoutError')
        self.assertEqual(self.error['code'],'rua_wait_response_timeout')
        self.assertEqual(self.error['message'],'5G 等待响应超时')
        self.assertIn('wait_response_ms',self.row)
        self.assertNotIn('read_ms',self.row)
        self.conn.request.assert_called_once()

    def test_early_disconnect_is_not_timeout(self):
        self.conn.getresponse.side_effect=RemoteDisconnected('private-exception')
        self.post()
        self.assertEqual(self.row['error'],'RemoteDisconnected')
        self.assertEqual(self.error['code'],'rua_wait_response_failed')

    def test_connection_timeout_never_writes(self):
        self.conn.connect.side_effect=TimeoutError('private-exception')
        self.post()
        self.assertEqual(self.error['code'],'rua_connect_timeout')
        self.assertIn('connect_ms',self.row)
        self.assertNotIn('write_ms',self.row)
        self.conn.request.assert_not_called()

    def test_write_failure(self):
        self.front.mode='ssh'
        self.conn.request.side_effect=BrokenPipeError('private-exception')
        self.post()
        self.assertEqual(self.error['code'],'rua_write_failed')
        self.assertEqual(self.error['message'],'Wi-Fi SSH 发送请求失败')
        self.assertIn('write_ms',self.row)
        self.conn.getresponse.assert_not_called()

    def test_read_timeout(self):
        self.response.read.side_effect=TimeoutError('private-exception')
        self.post()
        self.assertEqual(self.error['code'],'rua_read_timeout')
        for key in ('write_ms','wait_response_ms','read_ms'):
            self.assertIn(key,self.row)

    def test_legacy_edge_502_is_sanitized(self):
        self.response.status=502
        self.response.read.return_value=b'private-error'
        self.post()
        self.assertIsNone(self.row['error'])
        self.assertEqual(self.error['source'],'edge')
        self.assertEqual(self.error['code'],'rua_transport_failed')

    def test_edge_timeout_is_distinct_from_local_timeout(self):
        self.response.status=502
        self.response.read.return_value=t.failure_body(dict(phase='read'),'edge',True)
        self.post()
        self.assertIsNone(self.row['error'])
        self.assertEqual(self.error['source'],'edge')
        self.assertEqual(self.error['code'],'rua_read_timeout')

    def test_reject_wrong_reply(self):
        self.response.getheader.side_effect={'X-RUA-Request':'1'*24,t.BACKEND_HEADER:'0.001'}.get
        self.post()
        self.assertEqual(self.error['code'],'rua_validate_failed')

    def test_missing_or_invalid_timing_keeps_valid_reply(self):
        with patch.object(t,'ms',return_value=20.0):
            for value in (None,'','NaN','inf','-4','0.000','1e1','10, 20','1.2345',
                          '1\n','1.0 ms','60.001','999999999','一'):
                with self.subTest(value=value):
                    self.response.getheader.side_effect={
                        'X-RUA-Request':'0'*24,t.BACKEND_HEADER:value}.get
                    self.post(success=True)
                    self.assertIsNone(self.row['backend_ms'])
                    self.assertIsNone(self.row['communication_ms'])

    def test_timing_on_ssh_fresh_and_reused_connection(self):
        self.front.mode='ssh'
        self.response.getheader.side_effect={
            'X-RUA-Request':'0'*24,t.BACKEND_HEADER:'5.125'}.get
        with patch.object(t,'ms',return_value=20.0):
            for expected in (74.875,54.875):
                self.post(success=True)
                self.assertEqual(self.row['backend_ms'],5.125)
                self.assertEqual(self.row['communication_ms'],expected)
        self.conn.connect.assert_called_once()

    def test_legacy_without_request_echo_never_uses_timing(self):
        self.link.optimized=False
        self.response.getheader.side_effect={t.BACKEND_HEADER:'5.000'}.get
        with patch.object(t,'ms',return_value=20.0):
            self.post(success=True)
        self.assertIsNone(self.row['backend_ms'])
        self.assertIsNone(self.row['communication_ms'])

    def test_auth_required(self):
        self.post(auth=False)
        self.conn.connect.assert_not_called()
        self.conn.request.assert_not_called()


class TimingIntegration(TestCase):
    def test_matched_edge_duration_reaches_ue_event_and_log(self):
        # Use the loopback protocol fixture, including its mock vLLM endpoint.
        rig=test_link.Protocol()
        self.addCleanup(rig.doCleanups)
        rig.setUp()
        rig.front.mode='5g'
        rig.front.session='test'
        rig.front.tap=Mock()
        for _ in range(2):
            self.assertEqual(rig.post([b'sample']),200)
            event=rig.front.tap.publish.call_args.args[0]
            self.assertEqual(event['kind'],'result')
            rows={side:r for side,r in rig.rows if r['request']==event['request']}
            ue=rows['ue']
            self.assertGreater(ue['backend_ms'],0)
            self.assertEqual(ue['backend_ms'],rows['edge']['backend_ms'])
            exchange=sum(ue.get(k,0) for k in ('connect_ms','write_ms','wait_response_ms','read_ms'))
            self.assertAlmostEqual(ue['communication_ms'],exchange-ue['backend_ms'],places=3)
            for key in ('backend_ms','communication_ms'):
                self.assertEqual(event[key],ue[key])


if __name__=='__main__':main()
