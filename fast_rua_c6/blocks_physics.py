"""Isaac Sim process. Only arm and jaw drive targets are ever written."""
import json
import os
from pathlib import Path
import sys
import time
import traceback

import g6_live as sim
import carb
import numpy as np
import omni.physx
import omni.physics.tensors
import omni.timeline
from pxr import PhysicsSchemaTools, Usd, UsdGeom, UsdPhysics, UsdUtils
from g6_clearance import JOINTS, JAW_RADIUS, jaw_angle

OUT = Path(os.environ["CGXI_ROS_OUTPUT"])
BASE = Path(__file__).resolve().parent
DT = 1/240
CUBES = ("/World/YellowCube","/World/BlueCube")
PADS = ("/World/RightArm/AG105_LeftPad","/World/RightArm/AG105_RightPad")


def main():
    limit = int(os.environ["PRED_STEPS"])
    assert limit%16==0
    layout = json.loads((BASE/"layout.json").read_text())
    stage = Usd.Stage.Open(layout["stage"])
    assert UsdGeom.GetStageMetersPerUnit(stage)==1
    assert not any(stage.GetPrimAtPath("/World/"+p).IsActive() for p in ("YellowToy","Stuffing","PaperGoal"))
    for path in CUBES:
        prim = stage.GetPrimAtPath(path)
        assert UsdGeom.Cube(prim).GetSizeAttr().Get()==.08
        assert prim.HasAPI(UsdPhysics.CollisionAPI) and prim.HasAPI(UsdPhysics.RigidBodyAPI)
        assert not UsdPhysics.RigidBodyAPI(prim).GetKinematicEnabledAttr().Get()
    tool = stage.GetPrimAtPath("/World/RightArm/LB80_ToolSide/AG105_145")
    force = sim.GRIP_PERCENT*tool.GetAttribute("ag105:ratedForcePerJawN").Get()/100
    timeline = omni.timeline.get_timeline_interface()
    timeline.set_end_time(86400.)
    carb.settings.get_settings().set_bool("/physics/disableContactProcessing",False)
    carb.settings.get_settings().set_int("/persistent/physics/numThreads",0)
    sim.configure_timing(stage,timeline)
    carb.settings.get_settings().set_bool("/physics/updateToUsd",False)
    cache = UsdUtils.StageCache.Get()
    sid = cache.Insert(stage)
    phys = omni.physx.get_physx_simulation_interface()
    phys.attach_stage(sid.ToLongInt())
    for i in range(72):
        phys.simulate(DT,i*DT)
        phys.fetch_results()
    tensors = omni.physics.tensors.create_simulation_view("numpy",sid.ToLongInt())
    arm = tensors.create_articulation_view("/World/RightArm/root_joint")
    bodies = [tensors.create_rigid_body_view(path) for path in CUBES]
    assert arm.count==1 and all(b.count==1 for b in bodies)
    names = arm.get_metatype(0).dof_names
    joints = [names.index(j) for j in JOINTS[1:7]]
    motors = [names.index(j) for j in JOINTS[8::2]]
    links = [p.removeprefix("/World/") for p in arm.link_paths[0]]
    plates = [arm.link_paths[0].index(p) for p in PADS]
    targets = arm.get_dof_position_targets().copy()
    caps = arm.get_dof_max_forces().copy()
    ids = np.array([0],dtype=np.uint32)
    points = np.zeros((limit+121,7))
    points[0] = [*layout["initial_q_deg"],layout["initial_gap_mm"]/1000]
    np.testing.assert_allclose(np.rad2deg(arm.get_dof_positions()[0,joints]),points[0,:6],atol=.25)
    # 240 Hz contact history. For each block: left pad, right pad, table, other cube, other right link.
    hits = np.zeros(((limit+120)*12,2,5),bool)
    paths = {}
    errors = []
    def name(key):
        if key not in paths:
            paths[key] = str(PhysicsSchemaTools.intToSdfPath(key))
        return paths[key]
    def contact(headers,details):
        try:
            for h in headers:
                if not h.num_contact_data:
                    continue
                a,b = name(h.actor0),name(h.actor1)
                for actor,other,col in ((a,b,h.collider1),(b,a,h.collider0)):
                    if actor not in CUBES:
                        continue
                    i = CUBES.index(actor)
                    if other in PADS and name(col).endswith("/PadContact"):
                        k = PADS.index(other)
                    elif name(col).startswith("/World/ProfileFrame/Worktop"):
                        k = 2
                    elif other in CUBES:
                        k = 3
                    elif other.startswith("/World/RightArm/"):
                        k = 4
                    else:
                        continue
                    hits[tick,i,k] = True
        except Exception as e:
            errors.append(e)
    events = phys.subscribe_contact_report_events(contact)
    def observe():
        arms = arm.get_link_transforms().copy()
        cubes = np.stack([b.get_transforms()[0].copy() for b in bodies])[None]
        gap = (np.linalg.norm(arms[0,plates[0],:3]-arms[0,plates[1],:3])-.015)*1000
        state = np.r_[np.rad2deg(arm.get_dof_positions()[0,joints]),gap][None]
        return arms,cubes,state

    arms,cubes,st = observe()
    print("START",cubes[0].tolist(),links,flush=True)
    np.testing.assert_allclose(cubes[0,:,2],.840,atol=.001)
    history = []
    for i in range(limit+120):
        if i<limit and i%16==0:
            arms,cubes,st = observe()
            window = {}
            if i>=40:
                window = dict(recent=np.stack([h[1][0] for h in history[-120:]]),
                              contacts=hits[i*12-480:i*12])
            with (OUT/"obs.part").open("wb") as f:
                np.savez(f,arms=arms,cubes=cubes,state=st,step=i,links=links,**window)
            (OUT/"obs.part").rename(OUT/"obs.npz")
            wait = time.monotonic()
            while not (OUT/"act.npy").is_file():
                if time.monotonic()-wait>900:
                    raise TimeoutError("Policy timed out")
                time.sleep(.005)
            packet = np.load(OUT/"act.npy")
            (OUT/"act.npy").unlink()
            assert packet.shape==(1,16,7) and np.isfinite(packet).all()
            points[i+1:i+17] = packet[0]
            points[i+1:i+17,6] = np.clip(packet[0,:,6],.05,145)/1000
        if i>=limit:
            points[i+1] = points[limit]
        start,end = points[i:i+2]
        samples = start + np.arange(12)[:,None]/12*(end-start)
        drive = jaw_angle(samples[:,6])
        torque = force*np.sqrt(JAW_RADIUS**2-(samples[:,6]/2-.0085)**2)
        for k in range(12):
            tick = i*12+k
            if k%4==0:
                history.append(observe())
            targets[0,joints] = np.deg2rad(samples[k,:6])
            targets[0,motors] = drive[k]
            caps[0,motors] = torque[k]
            arm.set_dof_max_forces(caps,ids)
            arm.set_dof_position_targets(targets,ids)
            phys.simulate(DT,(tick+72)*DT)
            phys.fetch_results()
            if errors:
                raise errors[0]
        if i%80==0:
            print("STEP",i,np.round(history[-1][1][0,:,:3]*1000,1).tolist(),
                  round(float(history[-1][2][0,6]),1),flush=True)
    events = None
    arms,cubes,states = map(np.stack,zip(*history))
    assert np.isfinite(cubes).all() and np.isfinite(arms).all()
    np.savez(OUT/"results.npz",arm=arms,cubes=cubes,state=states,points=points,links=links,contacts=hits)
    (OUT/"contacts.json").write_text(json.dumps(dict(columns=["left","right","table","cube","arm"],
                                                   hz=240,counts=hits.sum(axis=0).tolist())))
    phys.detach_stage()
    cache.Erase(sid)


try:
    main()
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sim.app.close()
