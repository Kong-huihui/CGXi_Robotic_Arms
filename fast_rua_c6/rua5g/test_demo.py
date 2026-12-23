"""Standalone demo checks. No external process, camera, microphone or robot."""
import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import base64,json,time,unittest,subprocess
from unittest.mock import patch,Mock
import demo, demo_bus, transport
from edge_screen import EdgeScreen

class Dummy:
    def __init__(self,*a):pass
    def drain(self):return []
    def gpu(self):return (7,1580,16384)
    def close(self):pass

class Check(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        demo.configure()
        cls.app=demo.QApplication.instance() or demo.QApplication([])
    def test_sandbox(self):
        args=demo.management(demo.MODEL)
        self.assertIn('edge_service.py',args[-1])
        self.assertIn('ClearAllForwardings=yes',' '.join(args))
        self.assertNotIn('-L',args)
        subprocess.run(['bash','-n'],input=args[-1],text=True,check=True)
        self.assertIn('127.0.0.1:18729:127.0.0.1:22728',demo.ssh_args('1.2.3.4'))
        self.assertEqual(demo.ui.PORT,18728)
    def test_frames(self):
        def part(key,x):
            return [dict(type='text',text=key),dict(type='image_url',image_url={'url':'data:image/jpeg;base64,'+base64.b64encode(x).decode()})]
        pair=part('over_shoulder',b'beam')+part('wrist',b'tip')
        body={'messages':[dict(role='user',content=pair)]}
        self.assertEqual([base64.b64decode(x) for x in demo_bus.pictures(body)],[b'beam',b'tip'])
        body['messages'].append(dict(role='user',content=part('wrist',b'new')))
        self.assertEqual(demo_bus.pictures(body),['','bmV3'])
        body['messages'].append(dict(role='user',content=[]))
        self.assertEqual(demo_bus.pictures(body),['',''])
    def test_no_fallback(self):
        with patch.object(subprocess,'check_output',return_value=b'[{"dev":"enp5s0","prefsrc":"192.168.6.10"}]'):
            with self.assertRaises(RuntimeError):transport.wifi_route()
            with self.assertRaises(RuntimeError):transport.route()
    def test_fail_closed(self):
        with self.assertRaises(ValueError):transport.frontend(mode='auto')
    def test_switch_guard(self):
        with patch.object(demo,'Feed',Dummy),patch.object(demo.Demo,'start_cameras'):
            w=demo.Demo()
            self.app.processEvents()
            self.assertFalse(w.listen.isChecked())
            self.assertFalse(w.handsfree.isChecked())
            for attr,val in [('in_task',True),('pending',('test',20000.)),('resume_until',time.monotonic()+2)]:
                setattr(w,attr,val)
                w.path.setCurrentIndex(1)
                self.assertEqual(w.mode,'5g')
                self.assertEqual(w.path.currentIndex(),0)
                setattr(w,attr,False)
            w.path.setCurrentIndex(1)
            self.assertEqual(w.mode,'ssh')
            self.assertFalse(w.ready)
            self.assertFalse(w.can_send())
            w.close()
    def test_voice_preferences_during_link_changes(self):
        with patch.object(demo,'Feed',Dummy),patch.object(demo.Demo,'start_cameras'):
            w=demo.Demo()
            w.clock.stop()
            w.health_timer.stop()
            w.show()
            self.app.processEvents()
            w.handsfree.click()
            self.assertTrue(w.handsfree.isChecked() and w.listen.isChecked())
            self.assertIsNone(w.worker)
            self.assertTrue(w.resume_until)
            w.path.setCurrentIndex(1)
            self.assertEqual(w.mode,'ssh')
            self.assertTrue(w.handsfree.isChecked() and w.listen.isChecked())
            self.assertIsNone(w.pending)
            self.assertFalse(w.can_send())
            w.safety_hold=True
            self.assertFalse(w._idle())
            w.close()

    def test_clean_demo(self):
        with patch.object(demo,'Feed',Dummy),patch.object(demo.Demo,'start_cameras'):
            w=demo.Demo()
            self.app.processEvents()
            self.assertFalse(any('双图试传' in b.text() for b in w.findChildren(demo.QPushButton)))
            self.assertTrue(w.health_timer.isActive())
            w.append('Fast-RUA '+demo.MODEL,'决策内容','1.23 秒')
            w.append('你','原始指令','真机执行')
            content=w.chat.toPlainText()
            self.assertIn('决策内容',content)
            self.assertIn('真机执行',content)
            self.assertIn('本轮响应 1.23 秒',content)
            with patch.object(demo,'text',wraps=demo.text) as render:
                w.telemetry.grab()
                labels=[c.args[5] for c in render.call_args_list]
                self.assertIn('请求编号',labels)
                self.assertIn('上行正文',labels)
                self.assertIn('显存占用',labels)
                self.assertFalse({'模型探活','网关往返'} & set(labels))
            w.close()
    def test_timing_events_and_reset(self):
        with patch.object(demo,'Feed',Dummy),patch.object(demo.Demo,'start_cameras'):
            w=demo.Demo()
            self.app.processEvents()
            w.submitted_at=42.
            w.append('你','测试','真机执行')
            bar=w.timing
            e=dict(kind='result',mode='5g',request='0123abcd',at=44.,status=200,
                   elapsed_ms=1456.1,communication_ms=410.,backend_ms=1021.)
            self.assertFalse(bar.accept(dict(e,at=40.)))
            self.assertFalse(bar.accept(dict(e,kind='input',at=43.)))
            self.assertEqual(bar.values(43.5)[1][1],'0.50 s')
            self.assertTrue(bar.accept(e))
            w.append_timing(e)
            self.assertFalse(bar.accept(e))
            self.assertEqual([v for k,v,c in bar.values(45.)],['3.00 s','1.46 s','0.41 s','1.02 s'])
            self.assertIn('通信估算 0.41 s',w.chat.toPlainText())
            self.assertIn('模型推理 1.02 s',w.chat.toPlainText())
            self.assertTrue(bar.accept(dict(e,request='3456',status=502,at=45.)))
            self.assertEqual([v for k,v,c in bar.values(46.)][2:],['—','—'])
            bar.ended=46.
            self.assertEqual(bar.duration(500.),4.)
            self.assertFalse(bar.accept(dict(e,at=47.,request='123456')))
            w.clear_history()
            self.assertIsNone(bar.started)
            self.assertEqual(bar.values(50.)[0][1],'—')
            w.close()

    def test_clean_edge(self):
        import edge_screen
        w=EdgeScreen(Dummy())
        w.accept_event(dict(kind='result',mode='5g',session='abc',request='111111',
                            status=200,wire_up=250000,down=1200,elapsed_ms=345))
        with patch.object(edge_screen,'text',wraps=edge_screen.text) as render:
            w.grab()
            labels=[c.args[5] for c in render.call_args_list]
            self.assertIn('250.0 KB',labels)
            self.assertIn('1.20 KB',labels)
            self.assertFalse(any('网关' in s or '耗时' in s or ' ms' in s for s in labels))
        w.close()
    def test_late_and_return(self):
        w=EdgeScreen(Dummy())
        for mode in ['ssh','5g','ssh']:
            for kind in ['health','input','result']:
                w.accept_event(dict(mode=mode,session='same',status=200,request='aaaaaa',kind=kind,frames=[b'',b'']))
            self.assertEqual(w.mode,mode)
            self.assertEqual(w.current['kind'],'result')
            self.assertEqual(w.count,1)
        w.close()
    def test_switch_timeout_retry_and_stale_probe(self):
        with patch.object(demo,'Feed',Dummy),patch.object(demo.Demo,'start_cameras'):
            w=demo.Demo()
            self.app.processEvents()
            w.health_timer.stop()
            real=w.service
            w.service=Mock()
            w.service.state.return_value=demo.QProcess.Running
            w.key='check'
            w.relay=Mock(session='new')
            def probe(stage,online=False,session='new'):
                r=Mock(rua_session='check',rua_round=0,link_session=session)
                r.rawHeader.return_value=stage
                r.error.return_value=0 if online else 1
                r.readAll.return_value=json.dumps({'data':[{'id':transport.MODEL}]}).encode()
                w.health_reply=r
                w.health_done()
                self.assertIsNone(w.health_reply)
                r.deleteLater.assert_called_once()
            w.launch_time=time.monotonic()-70
            probe(b'edge')
            self.assertIn('加载中',w.status.text())
            probe(b'edge',True)
            self.assertTrue(w.ready)
            w.ready=False
            w.status.setText('正在验证链路')
            probe(b'timeout')
            self.assertIn('5G 连接超时',w.status.text())
            self.assertFalse(w.retry.isHidden())
            self.assertFalse(w.can_send())
            probe(b'edge',True,'old')
            self.assertFalse(w.ready)
            with patch.object(w,'change_mode') as switch:
                w.in_task=True
                w.reconnect()
                switch.assert_not_called()
                w.in_task=False
                w.reconnect()
                switch.assert_called_once()
            probe(b'edge',True)
            self.assertEqual(w.status.text(),'27B 在线')
            self.assertTrue(w.retry.isHidden())
            w.relay=None
            w.service=real
            w.close()

if __name__=='__main__':unittest.main()
