"""Headless PhysX batch replay. No controller connections, no rendered images."""
import os,json,traceback,sys,time,hashlib
from pathlib import Path
os.environ['CGXI_MEASURED_PICK']='1'
import g6_live as sim
import carb, omni.physx, omni.physics.tensors, omni.usd, omni.timeline
import numpy as np
from scipy.spatial.transform import Rotation
from pxr import UsdUtils,Usd,UsdGeom,UsdPhysics,Gf,PhysicsSchemaTools
from sim_ros2 import flat_toy as toy
from g6_clearance import JOINTS,JAW_RADIUS,jaw_angle

OUT=Path(os.environ['CGXI_ROS_OUTPUT'])
SCENES=Path(__file__).resolve().parent
layout=json.loads((SCENES/'layout.json').read_text())
data=layout['cases']
dt=1/240
phys=omni.physx.get_physx_simulation_interface()
def main():
    n=len(data)
    stride=int(os.environ.get('QUERY_STRIDE','16'))
    assert 1<=stride<=16
    limit=int(os.environ.get('PRED_STEPS','1444'))
    points=np.zeros((n,limit+121,7))
    points[:,0]=[*layout['initial_q_deg'],layout['initial_gap_mm']/1000]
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
                    if bad[j] is None and (k>=2 or not name(col).endswith('/PadContact')):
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
    np.testing.assert_allclose(initial[:,:2,3]-shifts[:,:2],np.array([[s['x_mm'],s['y_mm']] for s in data])/1000,atol=1e-6)
    plate=[links.index('RightArm/AG105_'+side+'Pad') for side in ['Left','Right']]
    stream=[]; states=[]; preds=[]
    tic=time.monotonic()
    alpha=np.arange(12,dtype=float)/12
    def observe():
        arms=arm.get_link_transforms()[np.argsort(ao)].copy()
        arms[:,:,:3]-=shifts[:,None,:]
        plush=body.get_root_transforms()[inv].copy()
        plush[:,:3]-=shifts
        comp=body.get_dof_positions()[inv][:,spring]*np.array([1,-1,1,-1])
        curr=arm.get_dof_positions()[np.argsort(ao)]
        gap=(np.linalg.norm(arms[:,plate[0],:3]-arms[:,plate[1],:3],axis=1)-.015)*1000
        return arms,plush,comp,np.c_[np.rad2deg(curr[:,joints]),gap]
    for i in range(limit+120):
        phase='policy' if i<limit else 'hold'
        arms,plush,comp,state=observe()
        assert np.isfinite(state).all()
        states.append(state)
        if i<limit and i%stride==0:
            with (OUT/'obs.part').open('wb') as f:
                np.savez(f,arms=arms,plush=plush,comp=comp,state=state,step=i,links=links)
            (OUT/'obs.part').rename(OUT/'obs.npz')
            wait=time.monotonic()
            while not (OUT/'act.npy').is_file():
                if time.monotonic()-wait>180:raise RuntimeError('Policy timed out')
                time.sleep(.005)
            p=np.load(OUT/'act.npy')
            (OUT/'act.npy').unlink()
            assert p.shape==(n,16,7) and np.isfinite(p).all()
            preds.append(p.copy())
            # Physical AG105 travel, matching the simulated joint limits.
            p[:,:,6]=np.clip(p[:,:,6],.05,145)/1000
            length=min(stride,limit-i)
            points[:,i+1:i+1+length]=p[:,:length]
        if i>=limit: points[:,i+1]=points[:,limit]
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
        pose=body.get_root_transforms()[inv].copy()
        delta=1000*(pose[:,:3]-initial[:,:3,3])
        degrees=(Rotation.from_quat(pose[:,3:])*Rotation.from_matrix(initial[:,:3,:3]).inv()).magnitude()*180/np.pi
        stream.append(np.column_stack((delta,degrees,tick-table<=4,tick-both<=4,tick-seen.max(axis=1)<=4,1000*q[inv])))
        if i%80==0 or i==limit-1:
            print('STEP',i,'dXYZ mm',np.round(delta,1).tolist(),'gap',state[:,-1].round(1),'both',tick-both<=4,flush=True)
    events=None
    log=np.array(stream)
    assert np.isfinite(log).all()
    arms,plush,comp,current=map(np.stack,zip(*baked))
    np.savez(OUT/'results.npz',log=log,state=np.stack(states),points=points,pred=np.stack(preds),arm=arms,pose=plush,comp=comp,links=links,initial=initial,shifts=shifts)
    (OUT/'contacts.json').write_text(json.dumps(bad))
    print('FINISH',round(time.monotonic()-tic,2),flush=True)
    phys.detach_stage()
    UsdUtils.StageCache.Get().Erase(stage)

try:main()
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sim.app.close()

