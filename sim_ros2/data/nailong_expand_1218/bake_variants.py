"""Headless PhysX batch replay. No controller connections, no rendered images."""
import os,json,traceback,sys,time,hashlib
from pathlib import Path
os.environ['CGXI_MEASURED_PICK']='1'
from isaacsim import SimulationApp
SimulationApp.DEFAULT_LAUNCHER_CONFIG["limit_cpu_threads"]=2
import g6_live as sim
import carb, omni.physx, omni.physics.tensors, omni.usd, omni.timeline
import numpy as np
from scipy.spatial.transform import Rotation
from pxr import UsdUtils,Usd,UsdGeom,UsdPhysics,Gf,PhysicsSchemaTools
from sim_ros2 import flat_toy as toy
SCENES=Path(os.environ['JOB'])/'out/simulation/beam_camera_200'
from g6_clearance import JOINTS,JAW_RADIUS,jaw_angle

OUT=Path(os.environ['CGXI_ROS_OUTPUT'])
PLANS=Path(os.environ['CGXI_PLANS'])
IDS=list(map(int,os.environ['CGXI_IDS'].split()))
dt=1/240
phys=omni.physx.get_physx_simulation_interface()

def main():
    n=len(IDS)
    assert 1 <= n <= 25 and len(set(IDS)) == n
    raw=[(PLANS/('%02d.json'%i)).read_bytes() for i in IDS]
    data=[json.loads(blob) for blob in raw]
    # Mixed groups differ only in stationary recovery time after retreat.
    schedules=[[p['phase'] for p in d['points']] for d in data]
    phases=max(schedules,key=len)
    def moving(s):
        return [p for p in s if p not in ('recover','rest')]
    assert all(moving(s)==moving(phases) for s in schedules)
    assert all(d['simulation_only'] and d['control_hz']==20 and
               d['scene']=='%02d.usda'%(i%1000) and d['physics_hz']==240
               for d,i in zip(data,IDS))
    def padded(d):
        pts=d['points']
        return pts+[pts[-1]]*(len(phases)-len(pts))
    points=np.array([[[*d['initial_q_deg'],d['initial_gap_mm']/1000]]+
                [[*p['joints_deg'],p['gap_mm']/1000] for p in padded(d)] for d in data])
    stage=Usd.Stage.CreateInMemory()
    UsdGeom.SetStageMetersPerUnit(stage,1.)
    UsdGeom.SetStageUpAxis(stage,'Z')
    UsdGeom.Xform.Define(stage,'/World')
    roots=['/World/E%03d'%j for j in range(n)]
    grid=[(x,y,0.) for x in range(-4,5,2) for y in range(-4,5,2)]
    shifts=np.array(sorted(grid,key=lambda p:p[0]**2+p[1]**2)[:n])
    initial=[]
    scene=stage.DefinePrim('/World/PhysicsScene')
    scene.GetReferences().AddReference(str(SCENES/data[0]['scene']),'/World/PhysicsScene')
    for j,(root,d) in enumerate(zip(roots,data)):
        env=UsdGeom.Xform.Define(stage,root)
        env.GetPrim().GetReferences().AddReference(str(SCENES/d['scene']),'/World')
        stage.OverridePrim(root+'/PhysicsScene').SetActive(False)
        env.AddTranslateOp().Set(Gf.Vec3d(*shifts[j]))
        env.MakeInvisible()
        p=stage.GetPrimAtPath(root+'/YellowToy')
        initial.append(np.array(UsdGeom.XformCache().GetLocalToWorldTransform(p)).T)
    initial=np.stack(initial)
    tool=stage.GetPrimAtPath(roots[0]+'/RightArm/LB80_ToolSide/AG105_145')
    force=sim.GRIP_PERCENT*tool.GetAttribute('ag105:ratedForcePerJawN').Get()/100
    timeline=omni.timeline.get_timeline_interface()
    timeline.set_end_time(86400.)
    carb.settings.get_settings().set_bool('/physics/disableContactProcessing',False)
    carb.settings.get_settings().set_int('/persistent/physics/numThreads',0)
    sim.configure_timing(stage,timeline)
    carb.settings.get_settings().set_bool('/physics/updateToUsd',False)
    stage_id=UsdUtils.StageCache.Get().Insert(stage).ToLongInt()
    phys.attach_stage(stage_id)
    for i in range(48):
        phys.simulate(dt,i*dt)
        phys.fetch_results()
    tensors=omni.physics.tensors.create_simulation_view('numpy',stage_id)
    arm=tensors.create_articulation_view('/World/E*/RightArm/root_joint')
    body=tensors.create_articulation_view('/World/E*/YellowToy')
    print('BATCH',arm.count,body.count,flush=True)
    assert arm.count==body.count==n
    def order(view):
        return np.array([roots.index('/'.join(paths[0].split('/')[:3])) for paths in view.link_paths])
    ao,bo=order(arm),order(body)
    inv=np.argsort(bo)
    names=arm.get_metatype(0).dof_names
    joints=[names.index(j) for j in JOINTS[1:7]]
    motors=[names.index(j) for j in JOINTS[8::2]]
    spring=[body.get_metatype(0).dof_names.index('Spring'+s.split('/')[-1]) for s in toy.LINKS]
    np.testing.assert_allclose(body.get_root_transforms()[inv,:3],initial[:,:3,3],atol=.002)
    np.testing.assert_allclose(np.rad2deg(arm.get_dof_positions()[:,joints]),points[ao,0,:6],atol=.25)
    targets=arm.get_dof_position_targets().copy()
    caps=arm.get_dof_max_forces().copy()
    loads=body.get_dof_position_targets().copy()
    ids=np.arange(n,dtype=np.uint32)
    memory=np.zeros((n,4))
    pads={root+'/RightArm/AG105_'+side+'Pad':(j,k) for j,root in enumerate(roots)
          for k,side in enumerate(('Left','Right'))}
    parts={root+path[6:]:(j,k) for j,root in enumerate(roots)
           for k,path in enumerate([*toy.LINKS,toy.TOY])}
    table=np.full(n,-100)
    both=table.copy()
    seen=np.full((n,2),-100)
    bad=[None]*n
    paths={}
    def name(key):
        if key not in paths:paths[key]=str(PhysicsSchemaTools.intToSdfPath(key))
        return paths[key]
    errors=[]
    def contacts(headers,details):
        try:
            for h in headers:
                if not h.num_contact_data:continue
                a,b=name(h.actor0),name(h.actor1)
                if a not in parts and b not in parts:continue
                other,part,col=(b,a,h.collider1) if a in parts else (a,b,h.collider0)
                j,k=parts[part]
                if other in pads:
                    if bad[j] is None and (k>=2 or not name(col).endswith('/PadContact') or
                           phase not in ('close','grip','lift','carry','lower','open')):
                        bad[j]=[tick,phase,part,name(col)]
                    start=h.contact_data_offset
                    v=sum((np.asarray(details[i].impulse) for i in range(start,start+h.num_contact_data)),np.zeros(3))
                    if v@v>(.1*dt)**2:
                        seen[j,pads[other][1]]=tick
                        if seen[j,0]==seen[j,1]:both[j]=tick
                elif name(col).startswith(roots[j]+'/ProfileFrame/Worktop'):
                    table[j]=tick
                elif other.startswith(roots[j]+'/RightArm/') and bad[j] is None:
                    bad[j]=[tick,phase,part,name(col)]
        except Exception as exc:errors.append(exc)
    events=phys.subscribe_contact_report_events(contacts)
    baked=[]
    links=[p.split('/',3)[-1] for p in arm.link_paths[0]]
    print('LINKS',links,flush=True)
    def frame():
        arms=arm.get_link_transforms()[np.argsort(ao)].copy()
        arms[:,:,:3]-=shifts[:,None,:]
        plush=body.get_root_transforms()[inv].copy()
        plush[:,:3]-=shifts
        comp=body.get_dof_positions()[inv][:,spring]*np.array([1,-1,1,-1])
        current=arm.get_dof_positions()[np.argsort(ao)]
        baked.append((arms,plush,comp,current))
    stream=[]
    missed=np.zeros(n,int)
    tic=time.monotonic()
    # Match the live simulation buffer: the first frame holds the parked pose.
    alpha=np.arange(12,dtype=float)/12
    for i,label in enumerate(phases):
        phase=phases[max(i-1,0)]
        start=points[ao,max(0,i-1)]
        end=points[ao,i]
        samples=start[None]+alpha[:,None,None]*(end-start)[None]
        samples[:,:,:6]=np.deg2rad(samples[:,:,:6])
        drive=jaw_angle(samples[:,:,6])
        torque=force*np.sqrt(JAW_RADIUS**2-(samples[:,:,6]/2-.0085)**2)
        for k in range(12):
            if k%4==0: frame()
            tick=12*i+k+1
            q=body.get_dof_positions()[:,spring].astype(float)
            memory+=-np.expm1(-dt/toy.RELAXATION_S)*(q-memory)
            loads[:,spring]=q-(q*(.75+.25*(q/toy.REFERENCE)**2)+toy.TRANSIENT*(q-memory))
            body.set_dof_position_targets(loads,ids)
            targets[:,joints]=samples[k,:,:6]
            targets[:,motors]=drive[k,:,None]
            caps[:,motors]=torque[k,:,None]
            if tick==1 or (start[:,6]!=end[:,6]).any():
                arm.set_dof_max_forces(caps,ids)
            arm.set_dof_position_targets(targets,ids)
            phys.simulate(dt,(tick-1)*dt)
            phys.fetch_results()
            if errors:raise errors[0]
            if phase in ('lift','carry','lower'):missed+=tick-both>4
        pose=body.get_root_transforms()[inv].copy()
        delta=1000*(pose[:,:3]-initial[:,:3,3])
        degrees=(Rotation.from_quat(pose[:,3:])*Rotation.from_matrix(initial[:,:3,:3]).inv()).magnitude()*180/np.pi
        stream.append(np.column_stack((delta,degrees,tick-table<=4,tick-both<=4,tick-seen.max(axis=1)<=4,1000*q[inv])))
        if i%200==0 or i in (501,561,656,1176,1475):
            print('AT',i,phase,int(sum(tick-both<=4)),delta[0].round(2),round(time.monotonic()-tic,2),flush=True)
    events=None
    log=np.array(stream)
    assert np.isfinite(log).all()
    np.save(OUT/'metrics.npy',log)
    arms,plush,comp,current=map(np.stack,zip(*baked))
    for j,(idx,d) in enumerate(zip(IDS,data)):
        ph=np.array(schedules[j])
        t=log[:len(ph),j]
        carry=t[ph=='carry']
        release=t[ph=='open']
        out=t[np.isin(ph,['retreat','recover','rest'])]
        approach=t[np.isin(ph,['approach','descend'])]
        target=np.subtract(d['goal_mm'][:2],d['start_mm'][:2])
        err=np.linalg.norm(out[:,:3]-np.r_[target,0],axis=1)
        checks=dict(start=bool(np.all(approach[:,4]) and np.linalg.norm(approach[:,:3],axis=1).max()<=2 and approach[:,3].max()<=2),
            contact=bad[j] is None,grasp=bool(t[499:502,5].all() and missed[j]==0),
            probe=bool(not t[544:562,4].any() and t[544:562,2].min()>0),
            carry=bool(not carry[:,4].any() and carry[:,2].min()>=80 and carry[:,3].max()<=5),
            open=bool(release[:,4].all()),
            placement=bool(out[:,4].all() and not out[:,6].any() and err.max()<=5 and out[:,3].max()<=2),
            recovered=bool(np.abs(t[ph=='rest',7:9]).max()<=.2))
        result=dict(id=idx%1000,variant=idx,passed=all(checks.values()),checks=checks,unexpected=bad[j],
             missed_steps=int(missed[j]),probe_mm=t[544:562,2].min(),carry_min_mm=carry[:,2].min(),
             carry_max_deg=carry[:,3].max(),final_error_mm=err[-1],final_rotation_deg=t[-1,3],
             rest_residual_mm=np.abs(t[ph=='rest',7:9]).max(),
             plan_sha256=hashlib.sha256(raw[j]).hexdigest(),batch=[a%1000 for a in IDS],batch_plans=[hashlib.sha256(r).hexdigest() for r in raw],
             steps=len(ph)*12,physics_hz=240,control_hz=20,shift=shifts[j].tolist())
        (OUT/('%02d.json'%idx)).write_text(json.dumps(result,indent=2,allow_nan=False))
        if result['passed']:
            h=len(ph)*3
            np.savez(OUT/('%02d.npz'%idx),arm=arms[:h,j],pose=plush[:h,j],comp=comp[:h,j],dof=current[:h,j],names=names,links=links)
        print('SCORE',idx,result['passed'],[k for k,v in checks.items() if not v],bad[j],round(carry[:,2].min(),2),round(err[-1],2),flush=True)
    phys.detach_stage()
    UsdUtils.StageCache.Get().Erase(stage)

try:main()
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sim.app.close()
