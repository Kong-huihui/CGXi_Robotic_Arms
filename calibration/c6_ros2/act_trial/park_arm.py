"""One fixed-jaw short open return using this run's measured start and verified PhysX samples."""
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
plan=json.loads((job/'return.json').read_text())
ref,status=json.loads((job/'snapshot.json').read_text())
from parking import STEPS as N
stagefile='sim_ros2/flat_d455.usda'
class Park(Guard):
    def prepare(self,stage):
        require(plan['session']==(job/'session').read_text().strip() and plan['snapshot']==ref['time']
                and plan['hz']==20 and plan['jaw']==self.jaw==ref["gripper"][-1]["0x0202"] and self.held_at is None,'source')
        self.fixed_jaw=True
        self.index=0
        self.q=np.array(plan['points'])
        self.q.flags.writeable=False
        require(self.q.shape==(N,6) and np.isfinite(self.q).all(),'bad samples')
        self.limits(self.q)
        require(np.max(abs(np.subtract(plan['start'],self.origin[0,:6])))<=Q_TOL,'start moved')
        from park_route import fixed_tool,route,GAP
        from sim_ros2.pico_right import metal_tips
        require(self.jaw==995 and not self.grasp and self.jaw_since is None and not self.dropped
                and self.curve.mm(self.jaw)/1000==GAP and not plan['contacts']
                and plan['physics_steps']==12*(N+12) and PERIOD==.05,'return source')
        np.testing.assert_array_equal(plan['start'],ref['q_deg'])
        start=np.array(plan['start'])
        self.fixed_motion=fixed_tool(self.models[0],self.motion.limits,start,metal_tips(stage))
        from sim_ros2 import pico_right as right
        fresh=Usd.Stage.Open(stagefile)
        os.environ["PICO_IK"]="rmpflow"
        os.environ["PICO_SIM_START"]=str(job/"mock/shadow.json")
        sg=right.prepare(fresh)
        sm=fixed_tool(sg,self.motion.limits,start,metal_tips(fresh))
        expected=route(sm,start)
        for a,b in zip(self.q,route(self.fixed_motion,start)):
            np.testing.assert_allclose(self.fixed_motion.tool(0,a)[0],self.fixed_motion.tool(0,b)[0],atol=2e-6,rtol=0)
        np.testing.assert_allclose(self.q,expected,atol=1e-5,rtol=0)
        prev=self.origin
        for q in self.q:
            pt=np.array([[*q,GAP]])
            require(np.all(abs(q-prev[0,:6])<=self.joint_rate*PERIOD),'path mismatch')
            for model in self.models: model.segment(prev,pt,'return')
            prev=pt
    def request(self):
        require(self.submitted is None and self.command_reg==self.jaw==ref["gripper"][-1]["0x0202"] and self.held_at is None,'jaw or pending')
        a=self.actual[0,:6]
        q=a if self.index==0 else self.q[min(self.index,N)-1]
        step=self.joint_rate*PERIOD
        require(np.all(abs(q-self.last_goal[0,:6])<=step) and np.all(abs(q-a)<=step),'joint rate')
        cmd=Request('arm' if self.index else 'start',tuple(q),self.jaw)
        pt=cmd.point(self.curve)
        for point in (self.actual,self.last_goal):
            for model in self.models: model.segment(point,pt,'live return')
        self.candidate=(cmd,self.index)
        return cmd
    def claim(self,cmd):
        # Separate preplanned source, bound to exact sample, ACK and fresh feedback.
        proof,self.candidate=self.candidate,None
        require(proof and proof[0] is cmd and proof[1]==self.index and self.submitted is None
                and cmd.kind==('arm' if self.index else 'start') and cmd.jaw==self.jaw==ref["gripper"][-1]["0x0202"]
                and np.array_equal(cmd.joints,self.actual[0,:6] if not self.index else self.q[min(self.index,N)-1]),
                'invalid return packet')
        self.submitted=proof
    def accepted(self,cmd,index):
        super().accepted(cmd,index)
        self.index+=1

def cycle(d,pair,mode,trace,fault=None):
    g=d.guard
    mock=isinstance(d,Mock)
    checking=mode=='check'
    d.idle(g.actual[0,:6])
    d.free_slot()
    due=clock()
    last=0.
    waited=False
    for i in range(N+2+12):
        if g.index==N+13: break
        if not mock: time.sleep(max(0,due-clock()))
        begin=clock()
        due=begin+PERIOD
        active=getattr(d,'active',False)
        row=d.read() if mock else pair.frame(i,None,streaming=active)
        if ((i==1 and fault in ('delay','twice')) or (i==2 and fault=='twice') or (i==5 and fault=='idle')):
            row.update(mode=103,moving=0,path_status=0)
        if i==5 and fault=='jaw': row['jaw_command']=500
        trace.append(row)
        require(row['path_status'] in STOPPED or (active and row['path_status']==1 and row['path_index']==d.path_index),'foreign path')
        require(row['speed']==status['speed'],'cabinet setting changed')
        wait_start=active and i==1 and g.index==1 and row['mode']==103 and not row['moving'] and row['path_status'] in STOPPED
        if waited: require(row['mode']!=103,'start unconfirmed')
        g.feedback(row,running=active and not wait_start)
        waited=wait_start
        row['tip_mm']=(1000*g.fixed_motion.tool(0,g.actual[0,:6])[0]).tolist()
        row['lag_deg']=float(max(abs(g.actual[0,:6]-g.last_goal[0,:6])))
        row.update(progress=min(N, max(0, g.index-1)), width_mm=g.width)
        if mode == 'move':
            with (out/'trace.jsonl').open('a') as live:
                print(json.dumps(row, allow_nan=False), file=live)
        if checking:
            if i==19: return
            continue
        if wait_start:
            row['kind']='wait_start'
            print('WAIT_SEED: stationary first mode 103, no write',flush=True)
            continue
        cmd=g.request()
        if not mock: time.sleep(max(0,last+PERIOD-clock()))
        if (out/'stop.request').exists() or (job/'stop.request').exists(): raise InterruptedError()
        row['kind']=cmd.kind
        row['target']=cmd.joints
        row['sent']=last=clock()
        d.submit(cmd)
        row['ack_ms']=(clock()-last)*1000
        g.accepted(cmd,i)
        if i%40==0: print(i,row['mode'],row['tip_mm'],row['lag_deg'],flush=True)
    return

def run(stage,mode,link,fault=None):
    mock=mode in ('mock','test')
    if mock:
        d=Mock(stage)
        d.record,d.status=ref,status
        d.q=np.array(ref['q_deg'])
        d.jaw=d.command=plan['jaw']
    else:
        d=(ReadOnly if mode=='check' else Cabinet)(stage,*link)
        require(d.status==status and all(ref[k]==d.record[k] for k in
                 ('ip','arm','tool','offset','dh','gripper','gripper_bus')),'changed configuration')
    g=d.guard=Park(stage,d.record,d.status)
    g.prepare(stage)
    (out/'start.json').write_text(json.dumps([d.record,d.status]))
    pair=None if mock else ParallelPair(d)
    trace=[]
    try:
        if pair: pair.ready()
        try:
            cycle(d,pair,mode,trace,fault)
        except InterruptedError:
            if not (job/'stop.request').exists() and not (out/'stop.request').exists():
                raise
            return
        finally:
            if getattr(d,'active',False):
                try: d.stop()
                finally:
                    d.verify_halt()
                    print('HALT VERIFIED',flush=True)
        if mode!='check':
            require(g.index==N+13,'incomplete')
            if mock: require(len(d.sent)==N+13 and d.stops==1 and d.jaw==plan['jaw'],'mock event mismatch')
        else: d.idle(g.actual[0,:6])
        report=dict(mode=mode,acked=g.index,arm_points=max(0,g.index-1),jaw_writes=0,
                    last_feedback=trace[-1]['tip_mm'],max_lag_deg=max(r['lag_deg'] for r in trace))
        (out/'result.json').write_text(json.dumps(report,indent=2))
        print(report)
    finally:
        (out/'trace.json').write_text(json.dumps(trace))
        if pair: pair.close()
if __name__=='__main__':
    mode=sys.argv[1]
    require(mode==out.name and mode in ('test','mock','move','check'),'bad mode')
    def interrupt(*_):
        (out/'stop.request').touch()
    signal.signal(signal.SIGTERM,interrupt)
    rclpy.init(args=[],signal_handler_options=SignalHandlerOptions.NO)
    try:
        stage=Usd.Stage.Open(stagefile)
        if mode=='test':
            run(stage,mode,None,'delay')
            for fault,expected in [('twice','start unconfirmed'),('idle','left passthrough'),('jaw','target changed')]:
                try: run(stage,mode,None,fault)
                except ClearanceError as e:
                    if expected not in str(e): raise
                    print(fault,'caught',e)
                else: raise RuntimeError('fault not caught')
        else:
            with connection() if mode in ('move','check') else nullcontext(None) as link:
                run(stage,mode,link)
    finally: rclpy.try_shutdown()
