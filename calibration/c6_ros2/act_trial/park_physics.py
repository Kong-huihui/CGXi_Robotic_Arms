import os,sys,json,traceback
from pathlib import Path
job=Path(os.environ['JOB'])
r,status=json.loads((job/'snapshot.json').read_text())
assert r['arm']=='Right'
os.environ['PICO_IK']='rmpflow'
os.environ['PICO_SIM_START']=str(job/'mock/shadow.json')
os.environ.update(CGXI_MEASURED_PICK='1',CGXI_TABLE_PICK='1')
from sim_ros2 import main as ros
import g6_live as sim
from sim_ros2 import pico_right as right
import numpy as np
sim.SCENE=Path.cwd()/'sim_ros2/flat_d455.usda'
from sim_ros2 import flat_toy as toy
from scipy.spatial.transform import Rotation
from sim_ros2 import table_layout
from park_route import fixed_tool,route,GAP
def prepare(stage):
    g=right.prepare(stage)
    os.environ['PICO_IK']='flat-pick'
    table_layout.marker(stage,g.table)
    # The normal return starts above the paper, after release.
    toy.REST_ROTATION=Rotation.identity()
    toy.build(stage,g.table,resting=True,start=np.array(table_layout.GOAL))
    return g
def run(c,context,timeline,loop):
    stage=context.get_stage()
    c.mode='pico'
    os.environ['PICO_IK']='rmpflow'
    q,_=right.check_start(c,stage)
    os.environ['PICO_IK']='flat-pick'
    m=fixed_tool(c.guard,c.limits,q,right.metal_tips(stage))
    p=m.tool(0,q)[0]
    print('START',p,q,flush=True)
    prev=c.buffered()
    path=[]
    for q in route(m,q):
        pt=np.array([[*q,GAP]])
        if np.any(abs(q-prev[0,:6])>c.speed[0]*sim.CONTROL_PERIOD): raise ValueError('rate')
        c.guard.segment(prev,pt,'return')
        path.append(pt)
        prev=pt
    n=len(path)
    dest=m.tool(0,q)[0]
    print('END',dest,q,flush=True)
    contacts=set()
    def hit(arm,part,collider):
        contacts.add((arm.split('/')[-1],part.split('/')[-1],collider.split('/')[-1]))
        raise RuntimeError(str(contacts))
    events=right.ToyFeedback(c,hit)
    filling=toy.Filling(events)
    loop.skin=toy.Cover(stage,events,c.guard.table,1/sim.RENDER_HZ)
    pads=[c.arms[0].links[k] for k in (9,11)]
    tips=right.metal_tips(stage)[:,:3]
    def position():
        links=c.arms[0].view.get_link_transforms()[0,pads]
        return (links[:,:3]+Rotation.from_quat(links[:,3:]).apply(tips)).mean(axis=0)*1000
    xyz=[position()]
    def goal():
        pt=path[min(c.control_points,n-1)]
        if events.error: raise events.error
        if c.control_points<=n+11 and events.status(c)['pads']: raise RuntimeError('unexpected approach contact')
        if c.control_points%100==0: print('step',c.control_points,position(),events.body.get_root_transforms()[0],flush=True)
        c.guard.tracking(c.measured,pt)
        c.guard.segment(c.buffered(),pt,'return measured')
        c.goal[0]=pt[0,:6]
        return (pt[0,6],)
    def step(dt):
        filling.step(dt)
        c.step(goal)
    loop.input_step=step
    loop.pick=events
    try:
        while c.control_points<n+12:
            loop.update()
            xyz.append(position())
        right.verify_links(c,stage)
        assert c.physics_steps==12*(n+12) and c.bus.tick==n+12
        end=xyz[-1]-xyz[0]
        np.testing.assert_allclose(xyz[-1],dest*1000,atol=1,rtol=0)
        recorded=[json.loads(line)['received_deg_m'] for line in (ros.OUTPUT/(c.session+'.jsonl')).read_text().splitlines()]
        np.testing.assert_allclose(np.array(recorded[:n]).reshape(n,7),np.array(path).reshape(n,7),atol=.00001,rtol=0)
        out=dict(session=c.session,snapshot=r['time'],start=r['q_deg'],jaw=r['gripper'][-1]['0x0202'],
                 tip_mm=(1000*p).tolist(),target_mm=(1000*dest).tolist(),hz=20,
                 physx_delta_mm=end.tolist(),physics_steps=c.physics_steps,
                 table_mm=float(c.minimum[0]*1000),frames=n,points=[x[0,:6].tolist() for x in path])
        if events.error: raise events.error
        assert not contacts
        out.update(contacts=[],end_mm=xyz[-1].tolist(),toy_pose=events.body.get_root_transforms()[0].tolist())
        print('SIM_OK' , {k:v for k,v in out.items() if k!='points'},flush=True)
        (ros.OUTPUT/'return.json').write_text(json.dumps(out,allow_nan=False))
    finally:
        events.events=None
        loop.input_step=loop.pick=loop.ctrl=None
try:
    ros.run_pico=lambda:sim.main(session=run,prepare_stage=prepare)
    ros.main()
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sim.app.close()
