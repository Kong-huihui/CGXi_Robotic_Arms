"""Single local C6 ACT trial. Native ACT temporal ensembling, 20 Hz with live cabinet feedback."""
import json,os,signal,subprocess,sys,time,uuid
from contextlib import nullcontext
from pathlib import Path
import numpy as np
import rclpy
from rclpy.signals import SignalHandlerOptions
from pxr import Usd
from pico_device import Mock,ReadOnly,Cabinet,STOPPED
from pico_guard import PERIOD,Q_TOL,require
from read_pose import connection
from parallel_feedback import ParallelPair, snapshot
from parallel_read import stationary
from sim_ros2.pico_right import midpoint,metal_tips
from sim_ros2.pico_input import STALE_NS
from act_feedback import Trial
import sigrec
from streaming import Stream
from temporal import CHUNK, PROFILE

out=Path(os.environ['OUT'])
job=out.parent
ipc=job/'ipc'
clock=time.monotonic

class StopRequested(InterruptedError):
    pass

def cancelled():
    if (job/'stop.request').exists() or (out/'stop.request').exists():
        raise StopRequested('stop requested')
def put(path,obj):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,allow_nan=False))
    tmp.replace(path)
def tip(g,tips):
    m=g.models[0]
    return midpoint(m.forward(m.angles(g.actual))[0],tips)*1000

def check_segments(g, path):
    """Check the fresh read-only window directly, without cabinet writes or emulated ACKs."""
    prev = g.actual
    for point in path:
        reg = g.curve.register(float(point[6]))
        target = np.array([[*point[:6], g.curve.mm(reg)/1000.]])
        for model in g.models:
            model.segment(prev, target, "ACT preview")
        prev = target
    print("CHECKED_WINDOW", len(path), flush=True)

def run(stage,mode,d,pair=None):
    mock=mode=='mock'
    check=mode=='check'
    ref,status=json.loads((job/'snapshot.json').read_text())
    folder=job/'check' if check else out
    if mock:
        d=Mock(stage)
        d.record,d.status=ref,status
        d.q=np.array(ref['q_deg'])
        d.jaw=d.command=995
        d.cached_at=None
    else:
        require(pair.device is d and type(d) is (ReadOnly if check else Cabinet), 'wrong ACT adapter')
        require(d.status==status and all(ref[k]==d.record[k] for k in
               ('ip','arm','tool','offset','dh','gripper','gripper_bus')),'cabinet or gripper changed')
    g=d.guard=Trial(stage,d.record,d.status,grasp=True)
    require(PERIOD==.05 and g.jaw==995 and g.held_at is None and not g.dropped
            and np.max(abs(g.origin[0,:6]-ref['q_deg']))<=Q_TOL,'policy start changed')
    g.seq=0
    g.just_jaw=False
    tips=metal_tips(stage)
    state='initial'
    last=0.
    last_begin=0.
    seed_wait=False
    step=0
    stop_hold=0
    count=0 if mock else pair.index
    num_jaw=0
    runid=uuid.uuid4().hex
    print('RUN',mode,runid,flush=True)
    dry=json.loads((job/'preview.json').read_text())['actions'] if mock else None
    def policy_ok():
        require(not (ipc/'camera.failed').exists() and not (ipc/'failed').exists() and not (ipc/'quit').exists(),'camera or inference failure')
        health=json.loads((ipc/'ready').read_text())
        require(health['epoch']==109 and health['chunk']==CHUNK and health['profile']==PROFILE,'wrong policy')
        os.kill(health['pid'],0)
    with (folder/'trace.jsonl').open('x',buffering=1) as log, (folder/'queries.jsonl').open('x',buffering=1) as queries:
        stream=Stream(ipc,runid,queries,dry)
        config=json.loads((job/'request.json').read_text())
        require(config["profile"]==PROFILE and stream.plan.stop==config["step_limit"],
                "inconsistent ACT profile")
        try:
            d.idle(g.origin[0,:6])
            d.free_slot()
            if not mock:
                policy_ok()
                require(not any((ipc/p).exists() for p in ('request','response')),'IPC not idle')
            try:
                while True:
                    cancelled()
                    # During play start the next feedback read after the previous
                    # ACK. Pace submissions below, leaving the balance of each
                    # period for RGB inference without a second 50 ms clock.
                    if not mock and g.seq<=1:
                        time.sleep(max(0,last_begin+PERIOD-clock()))
                    last_begin=clock()
                    active=getattr(d,'active',False)
                    row=d.read() if mock else pair.frame(count,None,streaming=active)
                    count+=1
                    if mock:row['received']=clock()
                    require(row['path_status'] in STOPPED or (active and row['path_status']==1 and row['path_index']==d.path_index),'foreign path')
                    require(row['speed']==status['speed'],'cabinet speed changed')
                    wait_start=active and g.seq==1 and row['mode']==103 and not row['moving'] and row['path_status'] in STOPPED
                    if seed_wait:require(row['mode']!=103,'start unconfirmed')
                    try:
                        g.feedback(row,running=active and not wait_start)
                    except Exception as exc:
                        put(folder/"fault.json",dict(error=str(exc),row=row,previous=g.jaw,
                            goal=g.command_reg,progress=step,micro=0,phase=state,
                            event="fault"))
                        raise
                    seed_wait=wait_start
                    row.update(held_reg=g.held_at, late_contact=g.late_contact)
                    xyz=tip(g,tips)
                    row.update(tip_mm=xyz.tolist(),width_mm=g.width,progress=step,chunk_start=step,micro=0,phase=state)
                    if wait_start:
                        row['kind']='wait_start'
                        log.write(json.dumps(row)+'\n')
                        continue
                    if not mock:
                        policy_ok()
                        for name in ('beam','right_wrist'):
                            import struct
                            with (ipc/(name+'.rgb')).open('rb') as image:
                                _,receipt,exposure=struct.unpack('<Qdd',image.read(24))
                            now=clock()
                            require(all(0<=now-v<STALE_NS*1e-9 for v in (receipt,exposure)),name+' visual age')
                    if not active and not check:
                        cmd=g.plan_point('start',g.actual[0,:6],g.jaw)
                        state='play'
                        defer=False
                    elif state=='play' or check:
                        action=stream.sample(step,row,g,cancelled,policy_ok)
                        if check:
                            check_segments(g, stream.preview)
                            break
                        row["predicted_reg"]=g.curve.register(float(action[6]))
                        cmd=g.target(action,d)
                        defer=cmd is None
                        if defer:cmd=g.arm()
                    elif state=='finish':
                        row.update(predicted_end=stream.plan.predicted_end,
                                   end_reason="learned" if stream.plan.predicted_end is not None else "limit")
                        if stop_hold>=12 and g.jaw_since is None:
                            log.write(json.dumps(row)+'\n')
                            break
                        cmd=g.arm()
                        stop_hold+=1
                    else:
                        cmd=g.arm()
                    if not mock:time.sleep(max(0,last+PERIOD-clock()))
                    cancelled()
                    if not mock:require(clock()-row['received']<.100,'stale feedback')
                    last=clock()
                    row.update(kind=cmd.kind,target=cmd.joints,reg=cmd.jaw,sent=last)
                    d.submit(cmd)
                    g.accepted(cmd,g.seq)
                    g.seq+=1
                    row['ack_ms']=(clock()-last)*1000
                    log.write(json.dumps(row)+'\n')
                    g.just_jaw=cmd.kind=='jaw'
                    num_jaw+=int(g.just_jaw)
                    if state=='play' and cmd.kind=='arm' and not defer:
                        step+=1
                        if step==stream.plan.stop:
                            print('END_POINT',step,'prediction',stream.plan.predicted_end,flush=True)
                            state='finish'
            except StopRequested:
                if mode != "move":
                    raise
                print("STOP_REQUESTED", step, flush=True)
                return
            finally:
                if getattr(d,'active',False):
                    try:d.stop()
                    finally:
                        if mock:d.verify_halt()
                        else:d.verify_halt(after_drop=row['gripper']['0x0201']==3)
                        print('HALT VERIFIED',flush=True)
            if check:
                d.idle(g.actual[0,:6]);d.free_slot()
                require(g.seq==0,'check cannot send')
            if mock: require(step==len(dry) and d.stops==1 and g.seq==1+len(dry)+12+num_jaw,'mock mismatch')
            print('FINISHED',mode,step,g.seq,num_jaw,xyz,g.width,flush=True)
        finally:
            if g.rate_fault is not None:
                put(folder/"fault.json",dict(error="joint rate", event="fault", row=row,
                    progress=step, phase=state, submitted=False, **g.rate_fault))

def wait_for(path):
    while not path.is_file():
        cancelled()
        if (ipc/'quit').exists():
            raise StopRequested("session closed")
        require(not (ipc/'camera.failed').exists() and not (ipc/'failed').exists(),
                "camera or inference failure")
        time.sleep(.005)
    cancelled()


def preflight(stage, d, pair):
    """One stationary measurement on the same pair used for the preview."""
    require(type(d) is ReadOnly and pair.device is d, 'read-only startup required')
    folder=job/'check'
    elapsed=[]
    due=clock()
    with (folder/'feedback.jsonl').open('x') as log:
        for i in range(8):
            time.sleep(max(0.,due-clock()))
            cancelled()
            start=clock()
            row=pair.frame(i,start+.100,streaming=i>0)
            stationary(d,row)
            elapsed.append(1000*(clock()-start))
            log.write(json.dumps(row,allow_nan=False)+'\n')
            due=start+PERIOD
    snapshot(d)
    g=d.guard
    xyz=tip(g,metal_tips(stage))
    put(folder/'measurement.json',dict(writes_enabled=False,motion_requests=0,gripper_writes=0,
        world_mm_xyzw=[*xyz.tolist(),*g.start[1].as_quat().tolist()],
        feedback_frames=len(elapsed),max_read_ms=max(elapsed),gap_mm=g.width))
    put(folder/'snapshot.json',[d.record,d.status])
    wait_for(ipc/'ready')
    require(json.loads((job/'snapshot.json').read_text())==[d.record,d.status],
            "wrong startup snapshot")
    run(stage,'check',d,pair)
    put(folder/'passed.json',dict(window=CHUNK,frames=pair.index))


def live(stage, mode, link):
    request=json.loads((job/'request.json').read_text())
    require(mode==request['mode'] and mode in ('move','check'), 'incorrect ACT request')
    with ParallelPair.open_readonly(stage,link) as pair:
        preflight(stage,pair.device,pair)
        if mode=='check':
            return
        # Only a move request can receive this second, post-preview manifest.
        wait_for(job/'launch.verified')
        subprocess.run(['sha256sum','--quiet','-c',str(job/'verified'),str(job/'launch.verified')],
                       check=True)
        cancelled()
        # Re-sample the cabinet, wiring, arm and jaw on the same handle.
        # The read-only tool process and ROS counters continue uninterrupted.
        d=Cabinet(stage,*link,grasp=True)
        snapshot(d)
        pair.device=d
        run(stage,'move',d,pair)


if __name__=='__main__':
    mode=sys.argv[1]
    require(out.name==mode and mode in ('check','mock','move'),'mode')
    def stop(*_):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    sigrec.install(out / "arm.signal")
    rclpy.init(args=[],signal_handler_options=SignalHandlerOptions.NO)
    try:
        stage=Usd.Stage.Open('sim_ros2/flat_d455.usda')
        with connection() if mode!='mock' else nullcontext(None) as link:
            if mode=='mock':run(stage,mode,None)
            else:live(stage,mode,link)
    except StopRequested:
        if not any(path.exists() for path in (ipc/'quit',out/'stop.request',job/'stop.request')):
            raise
        print('STOP_REQUESTED during startup',flush=True)
    finally:rclpy.try_shutdown()

