"""Offline regression of grasp and lift recovery. No ROS, cameras or cabinet."""
import sys
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace as Obj
import tempfile
import time
import unittest
from unittest.mock import patch

from prepare import CHECK, finish_regrip
import regrip as r


class Regrip(unittest.TestCase):
    def test_scope(self):
        for why in ('gripper object dropped','lost grasp without release'):
            self.assertTrue(r.candidate('lift',True,False,why))
            self.assertTrue(r.candidate('grip',True,False,why))
            self.assertFalse(r.candidate('grip',False,False,why))
            self.assertFalse(r.candidate('grip',True,True,why))
            self.assertFalse(r.candidate('close',True,False,why))
            self.assertFalse(r.candidate('lift',False,False,why))
            self.assertFalse(r.candidate('open',True,True,why))
            self.assertFalse(r.candidate('carry',True,False,why))
        self.assertFalse(r.candidate('lift',True,False,'operator stop'))

    def test_command(self):
        for pos,state,cmd,expected in [(346,3,346,339),(360,3,360,339),(341,3,341,339),
                (350,3,350,339),(350,2,350,None),
                (339,3,339,None),(346,2,346,None),(346,1,346,None),(345,3,346,None)]:
            row=dict(jaw_command=cmd,gripper={'0x0200':1,'0x0201':state,'0x0202':pos})
            if expected:
                self.assertEqual(r.target(row,cmd,339),expected)
            else:
                with self.assertRaises(ValueError):r.target(row,cmd,339)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=CHECK,prefix='review-test.')
        self.addCleanup(tmp.cleanup)
        self.job=j=Path(tmp.name)
        self.panel=p=j/'panel'
        self.out=d=j/'move'
        d.mkdir()
        p.mkdir()
        for path in [d/'controller.pid',p/'panel.pid',j/'launcher.pid',j/'observer.pid',j/'camera.ready']:
            path.write_text(str(os.getpid()))
        for path in [j/'observing',d/'begin',d/'halt_verified',p/'start-dummy']:
            path.touch()
        (j/'token').write_text('dummy')
        r.publish(j/'request.json',{'regrip_once':True})
        r.publish(p/'panel.json',dict(folder=str(j),mode='moving'))
        self.watch=dict(id='test',panel=str(p),since=time.monotonic()-2)
        r.publish(d/'regrip_watch.json',self.watch)
        for k in r.CAMERAS:
            (j/(k+'_held.png')).touch()
            now=time.monotonic()
            r.publish(j/(k+'.live'),dict(t=now,received=now,seq=5,review='test',matches=True))

    def test_stop(self):
        j,p=self.job,self.panel
        r.live(j,p,'dummy')
        for path in (p/'stop.request',j/'stop.request',self.out/'stop.request',p/'panel.closed',
                     j/'camera.failed',j/'camera.end',j/'cancel_observer'):
            path.touch()
            with self.assertRaises(InterruptedError):r.live(j,p,'dummy')
            path.unlink()
        (self.out/'halt_verified').unlink()
        with self.assertRaises(InterruptedError):r.live(j,p,'dummy')

    def test_unique(self):
        with self.assertRaises(ValueError):r.review(self.job,'held','old')
        r.review(self.job,'held','test')
        with self.assertRaises(FileExistsError):r.review(self.job,'held','test')
        (self.out/'jaw_attempt').touch()
        with self.assertRaises(ValueError):r.review(self.job,'held','test')

    def test_images(self):
        j,w=self.job,self.watch
        seq=r.check_images(j,w,.15)
        with self.assertRaises(ValueError):r.check_images(j,w,.15,seq)
        for k in r.CAMERAS:
            path=j/(k+'.live')
            orig=r.read(path)
            for bad in [dict(t=0),dict(received=0),dict(matches=False),dict(review='other')]:
                r.publish(path,{**orig,**bad})
                with self.assertRaises(ValueError):r.check_images(j,w,.15)
            r.publish(path,orig)

    def scenario(self, answer, change=False, stop=False, lost_ack=False,
                 phase='lift', final_state=2):
        # Exercise the complete stopped-arm branch with no hardware imports.
        import numpy as np
        j,p,d=self.job,self.panel,self.out
        (d/'regrip_watch.json').unlink()
        report=[]
        def require(ok,reason):
            if not ok:raise ValueError(reason)
        initial = 350 if phase=='grip' else 346
        def sample(device):
            if report:
                state=final_state
                pos=initial-3 if state==2 else 339
            else:
                state,pos=3,initial
            return dict(speed=15,jaw_command=339 if report else initial,
                        gripper={'0x0200':1,'0x0201':state,'0x0202':pos})
        def send(handle,index,length,data):
            report.append((index,length,data[0]))
            if lost_ack:
                raise TimeoutError('no write acknowledgement')
        def advance(_):
            if not (d/'regrip_watch.json').exists():return
            key=r.read(d/'regrip_watch.json')['id']
            for k in r.CAMERAS:
                f=j/(k+'.live')
                now=time.monotonic()
                r.publish(f,dict(t=now,received=now,review=key,seq=r.read(f)['seq']+1,
                                 matches=not (change and k=='beam')))
            if not (j/'regrip_observation.json').exists():
                r.review(j,answer,key)
                if stop:(p/'stop.request').touch()
        status=dict(speed=15)
        record={k:None for k in ('ip','arm','tool','offset','dh','gripper_bus')}
        guard=Obj(dropped=True,models=[Obj(segment=lambda *a:None)],width=59.02,
                  curve=Obj(mm=lambda g:57.94),actual=np.zeros((1,7)),record_goal=lambda *a:None)
        device=Obj(record=record,status=status,guard=guard)
        cabinet=Obj(record=record,status=status,active=False,sdk=Obj(cr_set_int16RegValue=send),handle=1)
        timer=Obj(token='dummy',events=dict(click=1,phase_grip=2),event=lambda x:None)
        if phase=='lift':
            timer.events['phase_lift']=3
        transfer=Obj(timer=timer,index=0,points=[dict(phase=phase,reg=339)],
                     command_reg=initial,grip_loss_reason='lost grasp without release')
        fake=dict(parallel_feedback=Obj(snapshot=sample),
                  pico_guard=Obj(PERIOD=.05,require=require,Request=lambda *a:Obj(point=lambda c:guard.actual)),
                  pico_device=Obj(ReadOnly=lambda *a,**kw:device),read_pose=Obj(check=lambda fn,*a:fn(*a)))
        fake['sim_ros2.pico_input']=Obj(STALE_NS=150000000)
        with patch.dict(sys.modules,fake), patch.object(r.time,'sleep',advance):
            outcome=r.handle(j,p,None,cabinet,transfer)
        result=r.read(d/'regrip_end.json')
        self.assertEqual(result,outcome)
        self.assertEqual(result['phase'],phase)
        self.assertFalse(result['arm_resumed'])
        self.assertEqual(result['attempted'],bool(report),result)
        self.assertEqual(result['acknowledged'],bool(report) and not lost_ack,result)
        self.assertEqual(result['held'],bool(report) and not lost_ack and final_state==2,result)
        return report

    def test_one_write(self):
        self.assertEqual(self.scenario('held'),[(103,1,339)])

    def test_grip_dwell_contact_before_target(self):
        self.assertEqual(self.scenario('held',phase='grip'),[(103,1,339)])
        self.assertEqual(r.read(self.out/'regrip_watch.json')['initial'],350)
        st = self.job/'status'
        st.mkdir()
        row = dict(mode=103,moving=0,jaw_command=339,gripper={'0x0201':2,'0x0202':347})
        r.publish(st/'state.json',[{},dict(queue=0),row,[]])
        r.publish(self.panel/'panel.json',dict(mode='paused',folder=str(self.job)))
        finish_regrip(self.job,self.panel,subprocess.CompletedProcess([],0))
        summary=r.read(self.job/'regrip_summary.json')
        self.assertTrue(summary['verified_held'])
        self.assertFalse(summary['transfer_complete'])
        self.assertNotIn('中断',r.read(self.panel/'panel.json')['label'])
        row['gripper']['0x0201']=3
        r.publish(st/'state.json',[{},dict(queue=0),row,[]])
        with self.assertRaises(RuntimeError):
            finish_regrip(self.job,self.panel,subprocess.CompletedProcess([],0))
        self.assertFalse(r.read(self.job/'regrip_summary.json')['verified_held'])

    def test_empty_at_target_no_retry(self):
        self.assertEqual(self.scenario('held',phase='grip',final_state=1),[(103,1,339)])

    def test_lost_ack_no_retry(self):
        self.assertEqual(self.scenario('held',lost_ack=True),[(103,1,339)])

    def test_unclear(self):
        self.assertEqual(self.scenario('skip'),[])

    def test_changed_after_review(self):
        self.assertEqual(self.scenario('held',change=True),[])

    def test_cancel_after_review(self):
        self.assertEqual(self.scenario('held',stop=True),[])

    def test_archive(self):
        from tracker import HeldView,Image,np
        trial=CHECK/'trial.fi1795va'
        if not (trial/'after.HLFwwtqH').exists():self.skipTest('local images not present')
        for name in r.CAMERAS:
            def img(d):return np.asarray(Image.open(d/(name+'_site.png')))
            view=HeldView(name,img(trial/'after.HLFwwtqH'))
            self.assertTrue(view.matches(img(trial/'after.uwhfFuoV')))
            self.assertFalse(view.matches(img(trial)))
            self.assertFalse(view.matches(img(CHECK/'trial.8mnoucyo')))


if __name__=='__main__':unittest.main()
