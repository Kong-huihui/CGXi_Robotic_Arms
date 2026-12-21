"""One local cube transaction bound to the measured pose and a PhysX replay."""
from contextlib import nullcontext
import os, time, signal, sys, json
from pathlib import Path
import numpy as np
from pxr import Usd
import rclpy
from rclpy.signals import SignalHandlerOptions
from read_pose import connection
from parallel_feedback import ParallelPair
from pico_guard import Guard, Request, PERIOD, Q_TOL, require
from pico_device import Mock, Cabinet, ReadOnly, STOPPED
from g6_clearance import ClearanceError
out=Path(os.environ['OUT'])
job=out.parent
clock=time.monotonic
ref,status,*_=json.loads((job/'status/state.json').read_text())
case=job/'one'
plan=json.loads((case/'planned.json').read_text())
stagefile='sim_ros2/flat_d455.usda'
class Cube(Guard):
    def prepare(self):
        require(plan['time']==ref['time'] and not self.held_at and not self.dropped,'source')
        require(np.max(abs(self.origin[0,:6]-np.array(plan['initial'])[0,:6]))<=Q_TOL and
                self.jaw==ref['gripper'][-1]['0x0202'],'start mismatch')
        self.seq=[]
        pts=np.array(plan['points'])
        require(pts.shape[1:]==(7,) and np.isfinite(pts).all() and PERIOD==.05,'packet')
        expected=['approach','lower','close','lift','carry','place','release','clear','observe']
        if self.width<100:expected.insert(0,'open')
        if plan['sections'][0]['name']=='rise':expected.insert(0,'rise')
        require([s['name'] for s in plan['sections']]==expected,'sequence')
        require(not json.loads((case/'tray.json').read_text()),'tray contact')
        with np.load(case/'results.npz') as d:
            h=d['contacts']; c=d['cubes'][:,0,:,:3]
            np.testing.assert_allclose(d['points'][1:len(pts)+1],pts/[1,1,1,1,1,1,1000],atol=1e-8)
        target=int(plan['config'].get('target',0))
        require(not h[:,:,4].any() and np.isfinite(c).all(),'non-pad collision or invalid sim')
        print('Sim final',c[-1].tolist())
        a=0
        prev=self.origin
        for s in plan['sections']:
            b=s['end'];name=s['name'];reg=s.get('jaw')
            require(a<b<=len(pts),'section')
            if name in ('open','release','close'):
                require(reg==self.curve.register(76. if name=='close' else 116.) and
                        np.allclose(pts[a:b,:6],plan['initial'][0][:6] if not a else pts[a-1,:6]),'jaw section')
            else:require(reg is None,'arm section')
            if name in ('lift','carry','place'):require(h[a*12:b*12,target,:2].all(),'sim grip')
            for k in range(a,b):
                v=pts[k]/[1,1,1,1,1,1,1000]
                self.limits(v[:6])
                require(np.all(abs(v[:6]-prev[0,:6])<=self.joint_rate*PERIOD),'planned rate')
                for m in self.models:m.segment(prev,v[None],'planned '+name)
                prev=v[None]
                self.seq.append((name,tuple(v[:6]),reg if k==a else None,k==b-1))
            a=b
        self.started=False;self.index=0;self.writes=[]
    def request(self):
        require(self.submitted is None,'pending')
        if not self.started:
            require(self.index==0 and self.held_at is None and self.jaw==self.command_reg,'seed')
            return Request('start',tuple(self.actual[0,:6]),self.jaw)
        ph,q,reg,end=self.seq[self.index]
        held=self.held_at is not None
        if reg is not None:
            require(self.jaw_since is None and held==(ph=='release') and (reg<self.jaw)==(ph=='close'),'jaw phase')
            return Request('jaw',tuple(self.last_goal[0,:6]),reg)
        if ph not in ('open','close','release') or end:
            require(self.jaw_since is None,'gripper motion incomplete')
            require(held==(ph in ('close','lift','carry','place')),'grip not confirmed or not released')
        return Request('arm',q,self.jaw)
    def authorize(self,cmd):
        require(cmd==self.request() and self.candidate is None,'next')
        pt=cmd.point(self.curve)
        self.limits(pt[0,:6])
        # Rate limits apply to consecutive commands. Encoder tracking
        # lag is recorded independently and is not a commanded joint speed.
        require(np.all(abs(pt[0, :6] - self.last_goal[0, :6]) <=
                       self.joint_rate * PERIOD), 'arm rate')
        for cur in (self.actual, self.last_goal):
            for m in self.models:
                m.segment(cur, pt, 'live ' + self.seq[self.index][0])
        self.candidate=(cmd,self.index)
    def claim(self,cmd):
        proof,self.candidate=self.candidate,None
        require(proof and proof[0] is cmd and proof[1]==self.index and cmd==self.request(),'incorrect packet')
        self.submitted=proof
    def accepted(self,cmd,i):
        super().accepted(cmd,i)
        if cmd.kind=='start':self.started=True
        else:
            if cmd.kind=='jaw':self.writes.append(cmd.jaw)
            self.index+=1
def cycle(d,pair,mode,trace,fault):
    g=d.guard;mock=isinstance(d,Mock)
    d.idle(g.actual[0,:6]);d.free_slot()
    due=clock();last=0;waited=False;phase=None
    for i in range(len(g.seq)+2):
        if g.index==len(g.seq):break
        if not mock:time.sleep(max(0,due-clock()))
        due=clock()+PERIOD;active=getattr(d,'active',False)
        row=d.read() if mock else pair.frame(i,None,streaming=active)
        ph=g.seq[g.index][0] if g.started else 'seed'
        if mock:
            if i==1 and fault in ('delay','twice') or i==2 and fault=='twice':row.update(mode=103,moving=0,path_status=0)
            if ph=='carry' and fault=='idle':row.update(mode=103,moving=0,path_status=0)
            if d.command==460 and not d.jaw_ticks and fault!='empty':
                d.jaw=g.curve.register(80)
                row['gripper'].update({'0x0201':2,'0x0202':d.jaw})
            if ph=='carry' and fault=='drop':row['gripper']['0x0201']=3
        row.update(phase=ph,frame=g.index,tick=i)
        trace.append(row)
        require(row['path_status'] in STOPPED or (active and row['path_status']==1 and row['path_index']==d.path_index),'foreign path')
        require(row['speed']==status['speed'],'speed changed')
        wait=active and i==1 and row['mode']==103 and not row['moving'] and row['path_status'] in STOPPED
        require(not waited or row['mode']!=103,'start unconfirmed')
        g.feedback(row,running=active and not wait)
        waited=wait
        row['lag_deg']=float(max(abs(g.actual[0,:6]-g.last_goal[0,:6])))
        if mode=='check':
            if i==19:return
            continue
        if wait:continue
        if phase!=ph or i%80==0:
            if mode!='test':print(i,ph,round(g.width,2),row['gripper']['0x0201'],round(row['lag_deg'],3),flush=True)
            phase=ph
        cmd=g.request()
        g.authorize(cmd)
        if not mock:
            time.sleep(max(0,last+PERIOD-clock()))
            d.refresh_bus_for_submit(cmd, row)
            require(clock()-row['received']<.100,'stale feedback')
        if (out/'stop.request').exists() or (job/'stop.request').exists():raise InterruptedError()
        row.update(kind=cmd.kind,target=cmd.joints,jaw_target=cmd.jaw)
        row['sent']=last=clock()
        d.submit(cmd)
        g.accepted(cmd,i)
        row['ack_ms']=(clock()-last)*1000
        if mode=='move':
            with (out/'trace.jsonl').open('a') as f:print(json.dumps(row,allow_nan=False),file=f)
    require(g.index==len(g.seq) and g.held_at is None and g.jaw_since is None and g.writes==[s['jaw'] for s in plan['sections'] if 'jaw' in s],'incomplete')

def run(stage,mode,link,fault=''):
    mock=mode in ('mock','test')
    if mock:
        d=Mock(stage)
        d.q=np.array(ref['q_deg']);d.status,d.record=status,ref
        d.jaw=d.command=ref['gripper'][-1]['0x0202']
    else:
        d=(ReadOnly if mode=='check' else Cabinet)(stage,*link,grasp=True)
        require(d.status==status and all(ref[k]==d.record[k] for k in
            ('ip','arm','tool','offset','dh','gripper','gripper_bus')),'configuration changed')
    g=d.guard=Cube(stage,d.record,d.status,grasp=True)
    g.prepare()
    (out/'start.json').write_text(json.dumps([d.record,d.status]))
    pair=None if mock else ParallelPair(d)
    trace=[]
    try:
        if pair:pair.ready()
        try:cycle(d,pair,mode,trace,fault)
        finally:
            if getattr(d,'active',False):
                try:d.stop()
                finally:
                    if not mock:
                        d.verify_halt(after_drop=True)
                        print('HALT VERIFIED',flush=True)
                    else:require(d.stops==1 and not d.active,'mock stop')
        if mode=='check':d.idle(g.actual[0,:6])
        report=dict(mode=mode,acked=g.index,writes=g.writes,max_lag=max(r['lag_deg'] for r in trace))
        (out/'result.json').write_text(json.dumps(report))
        print(report)
    finally:
        if pair:pair.close()
        (out/'trace.json').write_text(json.dumps(trace))
if __name__=='__main__':
    mode=sys.argv[1]
    require(mode==out.name and mode in ('test','mock','move','check'),'bad mode')
    def interrupt(*_):(out/'stop.request').touch()
    signal.signal(signal.SIGTERM,interrupt)
    rclpy.init(args=[],signal_handler_options=SignalHandlerOptions.NO)
    try:
        stage=Usd.Stage.Open(stagefile)
        if mode=='test':
            run(stage,mode,None,'delay')
            for fault,expected in [('twice','start unconfirmed'),('idle','left passthrough'),('empty','grip not confirmed'),('drop','object dropped')]:
                try:run(stage,mode,None,fault)
                except ClearanceError as e:
                    if expected not in str(e):raise
                    print(fault,'caught',e)
                else:raise RuntimeError('fault not caught')
        else:
            with connection() if mode in ('move','check') else nullcontext(None) as link:run(stage,mode,link)
    finally:rclpy.try_shutdown()
