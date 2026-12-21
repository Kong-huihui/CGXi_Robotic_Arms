"""One measured C6 demonstration, then an unladen return to the training pose."""
import hashlib,json,os,sys,signal,time
import numpy as np
from pathlib import Path
from contextlib import nullcontext
from pxr import Usd
import rclpy
from rclpy.signals import SignalHandlerOptions
from read_pose import connection
from parallel_feedback import ParallelPair
from pico_device import ReadOnly,Cabinet,Mock,STOPPED
from pico_guard import Guard,Request,require,Q_TOL,PERIOD,AT_TARGET_COUNTS
from g6_clearance import ClearanceError
from sim_ros2.pico_right import midpoint,metal_tips
out=Path(os.environ['OUT'])
job=out.parent
def load(name):return json.loads((job/name).read_text())
ref,status=load('snapshot.json')
plan=load('plan/01.json')
result=load('sim/01.json')
points=plan['points']
frames=[(p['phase'],p['joints_deg'],p['reg'],p['gap_mm']) for p in points]
phases=[f[0] for f in frames]
boundaries={max(i for i,x in enumerate(phases) if x==y) for y in ('descend','close','open','retreat')}
contact=phases.index('grip')-1
release=phases.index('open')
clock=time.monotonic
class Transfer(Guard):
    def prepare(self):
        require(self.jaw==995 and self.held_at is None and self.grasp and self.jaw_since is None,'not empty open')
        require(plan['snapshot']==ref['time'] and result['passed'] and all(result['checks'].values())
                and result['plan_sha256']==hashlib.sha256((job/'plan/01.json').read_bytes()).hexdigest()
                and len(frames)*12==result['steps'] and result['physics_hz']==240
                and result['control_hz']==plan['control_hz']==20 and PERIOD==.05,'wrong source')
        require(max(abs(self.origin[0,:6]-ref['q_deg']))<=Q_TOL and
                np.max(abs(np.subtract(self.origin[0,:6],plan['initial_q_deg'])))<=Q_TOL,'start changed')
        require(np.max(abs(np.subtract(points[-1]['joints_deg'],plan['initial_q_deg'])))<=Q_TOL,'return pose')
        prev=self.origin
        for i,(phase,q,jaw,w) in enumerate(frames):
            require(points[i]['issue_ms']==(i+1)*50 and points[i]['record']==(i<plan['demo_points']),'timing changed')
            if jaw==339:
                require(contact<=i<release and phase in ('close','grip','lift','carry','lower')
                        and abs(w-self.curve.mm(345))<1e-4,'held geometry')
            else:
                require(jaw>=345 and (i<contact or i>=release) and self.curve.register(w)==jaw,'jaw profile')
            a=np.array(q)
            self.limits(a)
            require(np.all(abs(a-prev[0,:6])<=self.joint_rate*PERIOD),'rate')
            pt=np.array([[*q,w/1000]])
            for model in self.models:model.segment(prev,pt,phase)
            prev=pt
        self.index=0
        self.started=False
        self.writes=0
        self.holding=False
    def request(self):
        require(self.submitted is None and self.candidate is None,'unresolved target')
        if not self.started:
            require(self.index==0 and self.command_reg==self.jaw==995,'seed mismatch')
            return Request('start',tuple(self.actual[0,:6]),self.jaw)
        phase,q,reg,w=frames[self.index]
        held=self.held_at is not None
        if phase in ('lift','carry','lower'):
            require(held,'grip not confirmed before transport')
        if held:
            require(phase in ('close','grip','lift','carry','lower','open'),'unexpected held state')
            self.holding=True
            if phase!='open' or reg<=self.jaw+AT_TARGET_COUNTS:reg=self.command_reg
        if phase=='open':require(self.holding,'missing grip history')
        # Consume a new gap setpoint only after the preceding ACK and measured
        # completion. Repeated arm ticks continue through the 100 ms bus scans.
        # At junctions we finish the final gap command before advancing.
        end=self.index in boundaries
        if self.jaw_since is not None:
            if end:return None
        elif abs(reg-self.command_reg)>AT_TARGET_COUNTS or (end and reg!=self.command_reg):
            require(phase in ('descend','close','open','retreat') and
                    ((phase in ('open','retreat'))==(reg>self.command_reg)) and
                    (not held or (phase=='open' and reg>self.jaw+AT_TARGET_COUNTS)),'unplanned gripper command')
            return Request('jaw',tuple(self.last_goal[0,:6]),reg)
        return Request('arm',tuple(q),self.jaw if held else self.command_reg)
    def authorize(self,cmd):
        require(cmd is not None and cmd==self.request(),'not next verified sample')
        pt=cmd.point(self.curve)
        self.limits(pt[0,:6])
        for point in (self.actual,self.last_goal):
            require(np.all(abs(pt[0,:6]-point[0,:6])<=self.joint_rate*PERIOD),'arm rate')
            for model in self.models:model.segment(point,pt,'live '+frames[self.index][0])
        self.candidate=(cmd,self.index)
    def claim(self,cmd):
        proof,self.candidate=self.candidate,None
        require(proof and proof[0] is cmd and proof[1]==self.index and cmd==self.request(),'incorrect packet')
        self.submitted=proof
    def accepted(self,cmd,i):
        super().accepted(cmd,i)
        if cmd.kind=='start':self.started=True
        elif cmd.kind=='arm':self.index+=1
        else:self.writes+=1

def cycle(d,pair,mode,log,fault):
    g=d.guard
    mock=isinstance(d,Mock)
    d.idle(g.actual[0,:6])
    d.free_slot()
    last=0.
    due=clock()
    waited=False
    previous=None
    for i in range(10000):
        if not mock:time.sleep(max(0,due-clock()))
        due=clock()+PERIOD
        active=getattr(d,'active',False)
        phase=frames[g.index][0] if g.index<len(frames) else 'done'
        row=d.read() if mock else pair.frame(i,None,streaming=active)
        if mock:
            if i==1 and fault in ('seed','twice') or i==2 and fault=='twice':
                row.update(mode=103,moving=0,path_status=0)
            if fault!='empty' and phase in ('close','grip','lift','carry','lower','open') and not d.jaw_ticks and d.command<=339:
                d.jaw=345
                row['gripper'].update({'0x0201':2,'0x0202':d.jaw})
            if phase=='carry' and fault=='drop':row['gripper']['0x0201']=3
            if phase=='open' and fault=='stuck' and d.command>345:
                row['gripper'].update({'0x0201':2,'0x0202':345})
            if phase=='approach' and fault=='idle':row.update(mode=103,moving=0,path_status=0)
        row.update(phase=phase,frame=g.index,tick=i)
        log.write(json.dumps(row)+'\n')
        require(row['path_status'] in STOPPED or (active and row['path_status']==1 and row['path_index']==d.path_index),'foreign path')
        require(row['speed']==status['speed'],'speed changed')
        wait=active and i==1 and row['mode']==103 and not row['moving'] and row['path_status'] in STOPPED
        require(not waited or row['mode']!=103,'start unconfirmed')
        g.feedback(row,running=active and not wait)
        waited=wait
        if mode=='move':
            if (job/'stop.request').exists() or (job.parent/'stop.request').exists():
                raise InterruptedError('operator stop')
            if (job/'camera.failed').exists() or not (job/'camera.ready').exists() or (job.parent/'panel.closed').exists():
                raise RuntimeError('RGB recorder unavailable')
            os.kill(int((job/'camera.ready').read_text()),0)
            if previous!=phase or i%10==0:
                t=out/'progress.tmp'
                t.write_text(json.dumps(dict(phase=phase,frame=g.index,tick=i,gap=g.width,held=g.held_at is not None)))
                t.replace(out/'progress.json')
        if g.jaw_since is not None:
            require(i-g.jaw_since<70,'jaw did not settle')
        if previous!=phase:
            print('FEEDBACK',g.index,phase,row['gripper'],round(g.width,2),flush=True)
            previous=phase
        if mode=='check':
            if i==19:
                d.idle(g.actual[0,:6])
                return
            continue
        if wait:continue
        if phase=='done':
            require(g.held_at is None and g.jaw_since is None and abs(g.jaw-995)<=AT_TARGET_COUNTS,'release incomplete')
            return
        cmd=g.request()
        if not mock:time.sleep(max(0,last+PERIOD-clock()))
        if (out/'stop.request').exists() or (job/'stop.request').exists() or (job.parent/'stop.request').exists():raise InterruptedError()
        if cmd is None:
            require(g.jaw_since is not None and i-g.jaw_since<70,'jaw did not settle')
            continue
        if not mock and cmd.kind=='jaw' and d.cached_at is not None:d.refresh_bus()
        g.authorize(cmd)
        if not mock:require(clock()-row['received']<.100,'stale feedback')
        last=clock()
        d.submit(cmd)
        g.accepted(cmd,i)
        log.write(json.dumps(dict(ack=cmd.kind,tick=i,reg=cmd.jaw,q=cmd.joints,sent=last,accepted=clock(),jaw_target=g.command_reg))+'\n')
    raise RuntimeError('incomplete')

def run(mode,stage,link,fault=''):
    mock=mode in ('mock','test')
    if mock:
        d=Mock(stage)
        d.q=np.array(ref['q_deg'])
        d.status,d.record=status,ref
        d.jaw=d.command=995
    else:
        d=(ReadOnly if mode=='check' else Cabinet)(stage,*link,grasp=True)
        require(d.status==status and all(ref[k]==d.record[k] for k in
            ('ip','arm','tool','offset','dh','gripper','gripper_bus')),'configuration changed')
    g=d.guard=Transfer(stage,d.record,d.status,grasp=True)
    g.prepare()
    (out/'start.json').write_text(json.dumps([d.record,d.status]))
    pair=None if mock else ParallelPair(d)
    with (out/(fault+'trace.jsonl')).open('w',buffering=1) as log:
        try:
            if pair:pair.ready()
            try:cycle(d,pair,mode,log,fault)
            finally:
                if getattr(d,'active',False):
                    try:d.stop()
                    finally:
                        if not mock:d.verify_halt(after_drop=True)
                        else:require(d.stops==1 and not d.active,'mock stop')
                        print('HALT VERIFIED',flush=True)
            if mode!='check':require(g.index==len(frames) and g.holding,'incomplete trial')
            if not mock:
                d.sample_bus()
                row=d.read()
                d.idle(np.array(row['q_deg']))
                d.free_slot()
                (out/'after.json').write_text(json.dumps(row))
                if mode=='move':require(np.max(np.abs(np.subtract(row['q_deg'],frames[-1][1])))<=Q_TOL,'final position')
            report=dict(mode=mode,acked=g.index,jaw_writes=g.writes,held_seen=g.holding,final_mm=g.width,
                max_delta=float(max(abs(g.last_goal[0,:6]-g.actual[0,:6]))))
            print(report)
            (out/'result.json').write_text(json.dumps(report))
        finally:
            if pair:pair.close()
if __name__=='__main__':
    mode=sys.argv[1]
    require(mode==out.name and mode in ('test','mock','move','check'),'mode')
    def interrupt(*_):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupt)
    rclpy.init(args=[],signal_handler_options=SignalHandlerOptions.NO)
    try:
        stage=Usd.Stage.Open('sim_ros2/flat_d455.usda')
        if mode=='test':
            run(mode,stage,None,'seed')
            for fault,expected in [('twice','start unconfirmed'),('idle','left passthrough'),('empty','grip not confirmed'),('drop','object dropped'),('stuck','jaw did not settle')]:
                try:run(mode,stage,None,fault)
                except ClearanceError as e:
                    if expected not in str(e): raise
                    print(fault,'caught',e,flush=True)
                else:raise RuntimeError('failed test '+fault)
        else:
            with connection() if mode in ('check','move') else nullcontext(None) as link:
                run(mode,stage,link)
    finally:rclpy.try_shutdown()
