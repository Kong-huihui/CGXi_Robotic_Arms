"""Supervised visual servo trial with optional local episode recording."""
import hashlib,json,os,sys,signal,time
from collections import deque
import numpy as np
from pathlib import Path
from contextlib import nullcontext
from pxr import Usd
import rclpy
from rclpy.signals import SignalHandlerOptions
from read_pose import connection
from parallel_feedback import ParallelPair
from pico_device import ReadOnly,Cabinet,Mock,STOPPED
from visual import ANCHORS, Planner
from schedule import BOUNDARIES, CONTACT, RELEASE
from gate import Start
from profiles import settings
from pico_guard import Guard,Request,require,Q_TOL,PERIOD,AT_TARGET_COUNTS
from g6_clearance import ClearanceError
import regrip
from sim_ros2.pico_right import midpoint,metal_tips
out=Path(os.environ['OUT'])
job=out.parent
def load(name):return json.loads((job/name).read_text())
ref,status=load('snapshot.json')
plan=load('plan/direct.json')
panel_root=Path(os.environ['DATA']) if out.name=='move' else job
# Digest of run01's control rate and every (phase, jaw register, issue time).
# Avoid depending on the lifetime of the real dataset or a particular panel.
REFERENCE='1764637187ce8572e793670ae42f0c2384b3f7d7619aa5df2076f4a5e0f0ccb3'
request = load('request.json')
online = request['online']


def timing_digest(rows):
    encoded = json.dumps([plan['control_hz'], rows], separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


clock=time.monotonic
RELEASE_REBOUND_MM=2.0


class Transfer(Guard):
    def validate_jaw(self, i, p):
        phase, jaw, w = p['phase'], p['reg'], p['gap_mm']
        require(p['issue_ms'] == (i+1)*50, 'timing changed')
        if jaw == 339:
            require(CONTACT <= i < RELEASE and phase in ('close','grip','lift','carry','lower')
                    and abs(w-self.curve.mm(345)) < 1e-4, 'held geometry')
        else:
            require(jaw >= 345 and (i < CONTACT or i >= RELEASE) and self.curve.register(w) == jaw,
                    'jaw profile')

    def validate_full_path(self):
        rows = [[p['phase'],p['reg'],p['issue_ms']] for p in self.points]
        require(timing_digest(rows) == REFERENCE, 'timing or jaw profile changed')
        require(np.max(abs(np.subtract(self.points[-1]['joints_deg'],plan['initial_q_deg']))) <= Q_TOL,
                'return pose')
        prev = self.origin
        for i,p in enumerate(self.points):
            self.validate_jaw(i,p)
            q = np.array(p['joints_deg'])
            self.limits(q)
            require(np.all(abs(q-prev[0,:6]) <= self.joint_rate*PERIOD), 'rate')
            pt = np.array([[*q,p['gap_mm']/1000]])
            for model in self.models:
                model.segment(prev,pt,p['phase'])
            prev = pt

    def prepare(self, stage):
        require(self.jaw==995 and self.held_at is None and self.grasp and self.jaw_since is None,'not empty open')
        target=load('target.json')
        expected=settings(request['profile'],request['edge_deg'])
        require(all(target[k]==v for k,v in expected.items()),'unexpected orientation or grasp')
        if request.get('isaac'):
            from isaac_paths import adjusted,variants
            idx=plan['isaac_id']
            variant=list(variants(request['sample']))[idx-1]
            target=adjusted(target,variant)
            result=load(f'sim/{idx:02}.json')
            nominal=job/f'plan/{idx:02}.json'
            require(result['passed'] and all(result['checks'].values()) and
                    plan['source']=='isaac_physx' and plan['variation']==variant and
                    load('plan/selection.json')['chosen']==idx and
                    hashlib.sha256(nominal.read_bytes()).hexdigest()==plan['plan_sha256']==result['plan_sha256'],
                    'unverified Isaac path')
            reference=json.loads(nominal.read_text())['reference']
            require(dict(reference,source='isaac_physx',isaac_id=idx,plan_sha256=result['plan_sha256'])==plan,
                    'different path from physics run')
        else:
            require(plan['source']=='direct_wrist_rgbd' and 'variation' not in plan,'unexpected planner')
        require(plan['snapshot']==ref['time'] and plan['site']==target
                and plan['control_hz']==20 and PERIOD==.05,'incorrect visual reference')
        require(max(abs(self.origin[0,:6]-ref['q_deg']))<=Q_TOL and
                np.max(abs(np.subtract(self.origin[0,:6],plan['initial_q_deg'])))<=Q_TOL,'start changed')
        require(plan.get('online', False) is online, 'planner mode mismatch')
        self.servo=Planner(self,stage,plan,job)
        self.points=self.servo.points
        require(len(self.points)==1028,'timing changed')
        if online:
            require('points' not in plan and plan['anchors']==list(ANCHORS),'incorrect online plan')
        else:
            self.validate_full_path()
        self.index=0
        self.arm_acks=0
        self.missed=False
        self.started=False
        self.writes=0
        self.holding=False
        self.grip_loss_reason=None
        self.close_command=None
        self.arrived_close=None
        self.confirm_after=None
        self.delayed_contacts=0
        self.jaw_history=deque(maxlen=32)
        self.release_peak=None
        self.release_wait_ticks=0
        self.max_rebound_mm=0.
        self.extra_closes=0
        self.next_close=0.
        self.slip=None
        self.recovered=False

    def feedback(self,row,*,running,stopping=False):
        # Only an already confirmed grasp can enter the inline correction.
        # Keep the raw status (including 3) for the guard and the trace.
        if (running and not stopping and self.allow_extra_close and not self.extra_closes
                and not self.recovered and self.slip is None and self.holding
                and self.held_at is not None and not self.opening and self.jaw_since is None
                and self.index<len(self.points) and self.points[self.index]['phase'] in ('grip','lift')
                and row['gripper']['0x0201'] in (1,3)
                and row['gripper']['0x0202']==self.command_reg>self.points[self.index]['reg']==339):
            self.slip=regrip.Correction(self.read_end,self.command_reg)
        self.manual_recovery=self.slip is not None
        try:
            return super().feedback(row,running=running,stopping=stopping)
        finally:
            self.manual_recovery=False

    def jaw_feedback(self, state, reg):
        """A close can report position reached before it reports contact.

        Only the most recent acknowledged close in this grasp can qualify.
        The first release has its own bounded wait. Other moves use the guard.
        """
        phase=self.points[self.index]['phase'] if self.index<len(self.points) else 'done'
        pending=self.jaw_since is not None
        if self.slip:
            if not self.slip.issued:
                require(state in (1,3) and reg==self.slip.initial,'grip loss changed before correction')
                self.held_at=None
                self.dropped=state==3
                return
            if state==3:
                # The position scan can advance before the old loss latch clears.
                # A new 3 after motion/contact is still a fresh loss.
                require(self.dropped and pending and self.command_reg<=reg<=self.jaw,
                        'gripper object dropped again')
                return
            self.dropped=False
            super().jaw_feedback(state,reg)
            if state==2 and self.slip.confirm is None:
                self.slip.confirm=self.read_end+self.status['bus']['scan_ms']/1000
            return
        # First opening from contact at the paper. Only allow backward
        # moving samples within 2 mm of the peak. Arrival uses Guard as usual.
        if phase=='open' and pending and self.opening and self.held_at is not None and self.release_peak is None:
            self.release_peak=self.jaw
        if self.release_peak is not None:
            self.release_peak=max(self.release_peak,reg)
            drop=self.curve.mm(self.release_peak)-self.curve.mm(reg)
            self.max_rebound_mm=max(self.max_rebound_mm,drop)
            require(drop<=RELEASE_REBOUND_MM,'cumulative release reversal over 2 mm')
            if state==0 and self.held_at is None and reg<self.jaw:
                return
        at_pick=(self.started and self.grasp and not self.dropped and
                 not self.opening and phase in ('close','grip'))
        if (state==2 and self.held_at is None and not pending and at_pick
                and self.arrived_close is not None and self.arrived_close==self.command_reg):
            require(self.command_reg<=reg<=min(self.jaw+1,self.command_reg+AT_TARGET_COUNTS),
                    'unexpected gripper contact')
            # This is a measured contact. Hold dispatch until another bus
            # scan confirms it without a change in command or a release.
            self.held_at=reg
            self.arrived_close=None
            self.confirm_after=self.read_end+self.status['bus']['scan_ms']/1000
            self.delayed_contacts+=1
            return
        super().jaw_feedback(state,reg)
        if self.jaw_since is None:
            self.release_peak=None
        if self.confirm_after is not None:
            require(at_pick and state==2 and self.command_reg<=reg<=self.command_reg+AT_TARGET_COUNTS,
                    'inconsistent delayed contact')
            if self.read_start>=self.confirm_after:
                self.confirm_after=None
        if not at_pick or state!=1:
            self.arrived_close=None
        elif pending and self.jaw_since is None and self.command_reg==self.close_command:
            self.arrived_close=self.command_reg
            self.next_close=self.read_end+self.status['bus']['scan_ms']/1000

    def request(self):
        require(self.confirm_after is None,'contact verification pending')
        require(self.submitted is None and self.candidate is None,'unresolved target')
        if self.release_peak is not None and self.max_rebound_mm>0:
            return None
        if not self.started:
            require(self.index==0 and self.command_reg==self.jaw==995,'seed mismatch')
            return Request('start',tuple(self.actual[0,:6]),self.jaw)
        p=self.points[self.index]
        if self.slip:
            require(self.slip.ready and not self.slip.issued,'unverified correction')
            return Request('jaw',tuple(self.actual[0,:6]),self.slip.goal)
        phase,reg=p['phase'],p['reg']
        q=self.current
        require(q is not None,'no servo solution')
        held=self.held_at is not None
        # Stay on the final grip sample while the device still reports arrival.
        # Each new target follows a completed close, never an in-flight write.
        if (self.allow_extra_close and not held and phase=='grip'
                and self.points[self.index+1]['phase']=='lift'):
            if self.jaw_since is not None:return None
            reg=self.command_reg
            if self.arrived_close==reg and reg>0:
                width=max(self.curve.low,self.curve.mm(reg)-2.)
                return Request('jaw',tuple(self.last_goal[0,:6]),self.curve.register(width))
        if phase in ('lift','carry','lower'):
            require(held,'grip not confirmed before transport')
        if held:
            require(phase in ('close','grip','lift','carry','lower','open'),'unexpected held state')
            self.holding=True
            if phase!='open' or reg<=self.jaw+AT_TARGET_COUNTS:reg=self.command_reg
        if phase=='open':require(self.holding or self.missed,'missing grip history')
        # Consume a new gap setpoint only after the preceding ACK and measured
        # completion. Repeated arm ticks continue through the 100 ms bus scans.
        # At junctions we finish the final gap command before advancing.
        end=self.index in BOUNDARIES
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
            for model in self.models:model.segment(point,pt,'live '+self.points[self.index]['phase'])
        self.candidate=(cmd,self.index)
    def claim(self,cmd):
        proof,self.candidate=self.candidate,None
        require(proof and proof[0] is cmd and proof[1]==self.index and cmd==self.request(),'incorrect packet')
        self.submitted=proof
    def accepted(self,cmd,i):
        super().accepted(cmd,i)
        if cmd.kind=='start':self.started=True
        elif cmd.kind=='arm':
            self.arm_acks+=1
            self.index+=1
            if online and self.index==273 and self.arrived_close==0 and not self.holding:
                self.missed=True
                self.index=RELEASE
        else:
            phase=self.points[self.index]['phase']
            if self.slip:self.slip.issued=True
            elif phase=='grip':self.extra_closes+=1
            self.close_command=cmd.jaw if phase in ('close','grip') and not self.opening else None
            self.arrived_close=None
            self.writes+=1

def cycle(d,pair,mode,log,fault):
    g=d.guard
    mock=isinstance(d,Mock)
    d.idle(g.actual[0,:6])
    d.free_slot()
    last=0.
    due=clock()
    waited=False
    previous=None
    paced = mock and mode == 'mock' and request.get('paced',False)
    g.tick_costs=[]
    g.timeline=[]
    g.dispatch=[]
    for i in range(10000):
        if not mock or paced:time.sleep(max(0,due-clock()))
        tick_start=clock()
        due=tick_start+PERIOD
        active=getattr(d,'active',False)
        phase=g.points[g.index]['phase'] if g.index<len(g.points) else 'done'
        row=d.read() if mock else pair.frame(i,None,streaming=active)
        if mock:
            if i==1 and fault in ('seed','twice') or i==2 and fault=='twice':
                row.update(mode=103,moving=0,path_status=0)
            if fault.startswith('slip-'):
                from contact_replay import inject_slip
                inject_slip(d,g,row,fault)
            elif fault.startswith('late-'):
                from contact_replay import inject
                inject(d,g,row,fault)
            elif fault.startswith('release-'):
                from contact_replay import inject_release
                inject_release(d,g,row,fault,i)
            elif (fault not in ('empty','miss-return') and phase in ('close','grip','lift','carry','lower','open')
                  and not d.jaw_ticks and d.command<={'extra-close':326,'repeat-close':300}.get(fault,339)):
                d.jaw={'extra-close':333,'repeat-close':306}.get(fault,345)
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
        # Use the tool read interval, not the cached port configuration time.
        g.read_start=i*PERIOD if mock else row['tool_start']
        g.read_end=i*PERIOD if mock else row['tool_end']
        if mode=='move':
            g.jaw_history.append(dict(phase=phase,frame=g.index,tick=i,
                state=row['gripper']['0x0201'],position=row['gripper']['0x0202'],
                target=row['jaw_command'],previous=g.jaw,pending=g.jaw_since,
                arrived_close=g.arrived_close,held=g.held_at,opening=g.opening))
        try:
            g.feedback(row,running=active and not wait)
        except ClearanceError as exc:
            if (mode=='move' and active and request.get('regrip_once',False)
                    and not g.slip and not g.recovered and not g.extra_closes
                    and regrip.candidate(phase,g.holding and g.held_at is not None,g.opening,str(exc))):
                g.grip_loss_reason=str(exc)
            raise
        waited=wait
        if mode=='move':
            g.timer.measured(g)
            if (job/'stop.request').exists() or (panel_root/'stop.request').exists():
                raise InterruptedError('operator stop')
            if (job/'camera.failed').exists() or not (job/'camera.ready').exists() or (panel_root/'panel.closed').exists():
                raise RuntimeError('camera preview unavailable')
            os.kill(int((job/'camera.ready').read_text()),0)
            os.kill(int((panel_root/'panel.pid').read_text()),0)
            os.kill(int((job/'observer.pid').read_text()),0)
            if previous!=phase or i%10==0:
                t=out/'progress.tmp'
                t.write_text(json.dumps(dict(phase=phase,frame=g.index,tick=i,gap=g.width,held=g.held_at is not None)))
                t.replace(out/'progress.json')
        if g.jaw_since is not None:
            require(i-g.jaw_since<70,'jaw did not settle')
        if online and phase!='done':
            g.validate_jaw(g.index,g.points[g.index])
        g.current=g.servo.solve(g.index,mode,fault)
        if previous!=phase:
            if mode=='move':g.timer.event('phase_'+phase)
            print('VISION',g.servo.summary(),flush=True)
            print('FEEDBACK',g.index,phase,row['gripper'],round(g.width,2),flush=True)
            previous=phase
        if mode=='check':
            if i==19:
                d.idle(g.actual[0,:6])
                return
            continue
        if wait or g.confirm_after is not None:continue
        if g.slip:
            if (out/'stop.request').exists():raise InterruptedError('operator stop')
            if not g.slip.advance(g,row):continue
            if g.slip.issued:
                print('GRIP RESTORED',g.index,round(g.width,2),flush=True)
                g.recovered=True
                g.slip=None
                if mode=='move':g.timer.event('grip_restored')
        # One fresh bus scan distinguishes an arrival from late contact.
        if phase=='grip' and g.extra_closes and g.arrived_close is not None and g.read_start<g.next_close:continue
        if phase=='done':
            require(g.held_at is None and g.jaw_since is None and abs(g.jaw-995)<=AT_TARGET_COUNTS,'release incomplete')
            return
        cmd=g.request()
        if not mock:time.sleep(max(0,last+PERIOD-clock()))
        if (out/'stop.request').exists() or (job/'stop.request').exists() or (panel_root/'stop.request').exists():raise InterruptedError()
        if cmd is None:
            require(g.jaw_since is not None and i-g.jaw_since<70,'jaw did not settle')
            if g.release_peak is not None:g.release_wait_ticks+=1
            if mock:g.tick_costs.append(clock()-tick_start)
            continue
        if not mock and cmd.kind=='jaw' and d.cached_at is not None:d.refresh_bus()
        g.authorize(cmd)
        if not mock:require(clock()-row['received']<.100,'stale feedback')
        last=clock()
        if mode=='move' and cmd.kind=='start':(out/'begin').touch(exist_ok=False)
        if mode=='move' and g.slip:(out/'jaw_attempt').touch(exist_ok=False)
        sent_wall=time.time()
        d.submit(cmd)
        if mode=='move' and g.slip:g.timer.event('inline_regrip',sent_wall)
        if mode=='move' and cmd.kind=='start':g.timer.event('seed',sent_wall)
        if mode=='move' and cmd.kind=='arm' and max(abs(np.subtract(cmd.joints,g.origin[0,:6])))>Q_TOL:
            g.timer.event('joint_target',sent_wall)
        g.accepted(cmd,i)
        if mock:
            if cmd.kind=='arm':
                p=g.points[row['frame']]
                g.timeline.append([p['phase'],p['reg'],p['issue_ms']])
                g.dispatch.append(cmd.joints)
            g.tick_costs.append(clock()-tick_start)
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
    g.prepare(stage)
    g.allow_extra_close=(mode=='move' and request.get('regrip_once',False)) or (mode=='test' and fault!='empty')
    (out/'start.json').write_text(json.dumps([d.record,d.status]))
    pair=None if mock else ParallelPair(d)
    trace=out/'trace.jsonl' if mode=='move' and request.get('episode') else os.devnull
    with open(trace,'w',buffering=1) as log:
        try:
            if pair:pair.ready()
            if mode=='move':
                g.timer=Start(job,out,panel_root)
                g.timer.wait(d)
            loss=None
            try:
                cycle(d,pair,mode,log,fault)
            except ClearanceError as exc:
                if mode!='move' or not d.active or g.grip_loss_reason!=str(exc):
                    raise
                loss=exc
            finally:
                if getattr(d,'active',False):
                    try:d.stop()
                    finally:
                        if not mock:d.verify_halt(after_drop=True)
                        else:require(d.stops==1 and not d.active,'mock stop')
                        if mode=='move':(out/'halt_verified').touch(exist_ok=False)
                        print('HALT VERIFIED',flush=True)
            if loss is not None:
                # The stopped grasp has its own outcome. Do not resume the
                # old stream or generate a completed pick-and-place report.
                outcome=regrip.handle(job,panel_root,stage,d,g)
                if not outcome['held']:
                    raise loss
                return
            if mode!='check':require(g.index==len(g.points) and (g.holding or g.missed),'incomplete trial')
            if not mock:
                d.sample_bus()
                row=d.read()
                d.idle(np.array(row['q_deg']))
                d.free_slot()
                (out/'after.json').write_text(json.dumps(row))
                if mode=='move':require(np.max(np.abs(np.subtract(row['q_deg'],plan['initial_q_deg'])))<=Q_TOL,'final position')
            report=dict(servo=g.servo.summary(),mode=mode,acked=g.arm_acks,jaw_writes=g.writes,held_seen=g.holding,final_mm=g.width,
                delayed_contacts=g.delayed_contacts,extra_close=bool(g.extra_closes),extra_closes=g.extra_closes,missed=g.missed,
                recovered=g.recovered,release_wait_ticks=g.release_wait_ticks,max_rebound_mm=g.max_rebound_mm,
                max_delta=float(max(abs(g.last_goal[0,:6]-g.actual[0,:6]))))
            if g.servo.durations:
                report['solve']=g.servo.timing()
            if mock:
                if fault=='miss-return':
                    from contact_replay import verify_miss
                    verify_miss(d,g)
                else:
                    require(timing_digest(g.timeline)==REFERENCE,'executed phase or jaw timing changed')
                if mode=='test':
                    if fault!='miss-return':
                        expected={'extra-close':[326],'repeat-close':[326,313,300]}.get(fault,[])
                        require([c.jaw for c in d.sent if c.kind=='jaw' and c.jaw<339]==expected,'unexpected extra close')
                if fault.startswith('late-'):
                    from contact_replay import verify
                    verify(d,g,fault)
                if fault.startswith('slip-'):
                    from contact_replay import verify_slip
                    verify_slip(d,g)
                if fault.startswith('release-'):
                    from contact_replay import verify_release
                    verify_release(d,g,fault)
                ms=np.array(g.tick_costs)*1000
                report['tick']=dict(count=len(ms),paced=bool(mode=='mock' and request.get('paced')),
                    p99_ms=float(np.percentile(ms,99)),max_ms=float(ms.max()),
                    over_period=int(np.count_nonzero(ms>PERIOD*1000)))
                if mode=='mock':
                    if request.get('isaac'):
                        tested=load(f"plan/{plan['isaac_id']:02}.json")['points']
                        error=np.max(np.abs(np.subtract(g.dispatch,[p['joints_deg'] for p in tested])))
                        require(error<=Q_TOL,'nominal joints differ from Isaac replay')
                        report['isaac_max_joint_error_deg']=float(error)
                    np.save(out/'dispatch.npy', np.array(g.dispatch))
            print(report)
            (out/'result.json').write_text(json.dumps(report))
        finally:
            if pair:pair.close()
            if mode=='move' and g.jaw_history and not (out/'result.json').exists():
                (out/'jaw_diagnostic.json').write_text(json.dumps(list(g.jaw_history),indent=2))
if __name__=='__main__':
    mode=sys.argv[1]
    require(mode==out.name and mode in ('test','mock','move','check'),'mode')
    def interrupt(*_):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupt)
    if mode=='move':
        import sigrec
        sigrec.install(out/'arm.signal')
        (out/'controller.pid').write_text(str(os.getpid()))
    rclpy.init(args=[],signal_handler_options=SignalHandlerOptions.NO)
    try:
        stage=Usd.Stage.Open('sim_ros2/flat_d455.usda')
        if mode=='test':
            run(mode,stage,None,'seed')
            run(mode,stage,None,'shift')
            from contact_replay import CONTACT_FAILURES,RELEASE_FAILURES
            if online:run(mode,stage,None,'miss-return')
            run(mode,stage,None,'slip-recover')
            run(mode,stage,None,'slip-latch')
            for case in ('extra-close','repeat-close','late-close','late-grip','release-rebound','release-arrival','release-under-limit'):
                run(mode,stage,None,case)
            from contact_replay import SLIP_FAILURES
            for fault,expected in [('twice','start unconfirmed'),('idle','left passthrough'),('empty','grip not confirmed'),('drop','object dropped'),('stuck','jaw did not settle'),('blocked','toy visual match lost'),('lostwrist','wrist target lost'),*CONTACT_FAILURES,*RELEASE_FAILURES,*SLIP_FAILURES]:
                try:run(mode,stage,None,fault)
                except ClearanceError as e:
                    if expected not in str(e): raise
                    print(fault,'caught',e,flush=True)
                else:raise RuntimeError('failed test '+fault)
        else:
            with connection() if mode in ('check','move') else nullcontext(None) as link:
                run(mode,stage,link)
    finally:rclpy.try_shutdown()
