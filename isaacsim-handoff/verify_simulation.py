"""Verify AG-105 opening, pad contact forces and wrist wrench in Isaac Sim."""
import os
import numpy as np
from isaac_ag105 import ARM, GRIPPER, MODEL, PADS, command_gripper
from isaacsim import SimulationApp

app=SimulationApp({"headless":True,"active_gpu":int(os.environ["ISAAC_GPU_INDEX"]),"multi_gpu":False,"anti_aliasing":0,
                   "disable_viewport_updates":True})
try:
    from pxr import Gf, PhysicsSchemaTools, PhysxSchema, UsdGeom, UsdPhysics
    import omni.physics.tensors
    import omni.timeline
    import omni.usd

    ctx=omni.usd.get_context()
    timeline=omni.timeline.get_timeline_interface()
    assert ctx.open_stage(str(MODEL))
    stage=ctx.get_stage()
    timeline.play()
    for _ in range(15):
        app.update()
    physics=omni.physics.tensors.create_simulation_view("numpy")
    robot=physics.create_articulation_view(f"{ARM}/root_joint")
    assert robot.count==1 and robot.max_dofs==10
    links=robot.link_paths[0]
    pads_idx=[links.index(path) for path in PADS]
    for command in (1000,800,500,200,40,0,1000):
        result=command_gripper(stage,command,30)
        for _ in range(255):
            app.update()
        poses=robot.get_link_transforms()[0]
        opening=float(np.linalg.norm(poses[pads_idx[0],:3]-poses[pads_idx[1],:3]))*1000-15
        assert abs(opening-result["opening_mm"])<.35,(opening,result)
        print("OPENING_OK",command,round(opening,3),round(result["opening_mm"],3),flush=True)
    timeline.stop()
    for _ in range(4):
        app.update()
    del robot,physics

    tf=UsdGeom.XformCache().GetLocalToWorldTransform(stage.GetPrimAtPath(GRIPPER))
    block=UsdGeom.Cube.Define(stage,"/World/ForceTestBlock")
    block.CreateSizeAttr(1)
    sc=Gf.Matrix4d(1).SetScale(Gf.Vec3d(.035,.055,.040))
    loc=Gf.Matrix4d(1).SetTranslate(Gf.Vec3d(0,.148,0))
    block.AddTransformOp().Set(sc*loc*tf)
    UsdPhysics.CollisionAPI.Apply(block.GetPrim())
    UsdPhysics.RigidBodyAPI.Apply(block.GetPrim()).CreateKinematicEnabledAttr(True)
    PhysxSchema.PhysxContactReportAPI.Apply(block.GetPrim()).CreateThresholdAttr(0.)
    import carb
    import omni.physx
    carb.settings.get_settings().set_bool("/physics/disableContactProcessing",False)
    observed={path:[] for path in PADS}
    def report(headers, data):
        for h in headers:
            actors={str(PhysicsSchemaTools.intToSdfPath(x)) for x in (h.actor0,h.actor1)}
            if h.num_contact_data and "/World/ForceTestBlock" in actors:
                for path in actors.intersection(observed):
                    impulse=sum((np.asarray(data[i].impulse,float) for i in range(h.contact_data_offset,h.contact_data_offset+h.num_contact_data)),np.zeros(3))
                    if np.linalg.norm(impulse)>0:
                        observed[path].append(float(np.linalg.norm(impulse))*60.)
    subscription=omni.physx.get_physx_simulation_interface().subscribe_contact_report_events(report)
    timeline.play()
    for _ in range(8):
        app.update()
    physics=omni.physics.tensors.create_simulation_view("numpy")
    robot=physics.create_articulation_view(f"{ARM}/root_joint")
    links=robot.link_paths[0]
    previous=0
    for percent in (20,60,100):
        for history in observed.values():
            history.clear()
        result=command_gripper(stage,0,percent)
        for _ in range(255):
            app.update()
        poses=robot.get_link_transforms()[0]
        padpos=[poses[links.index(path),:3] for path in PADS]
        assert abs(np.linalg.norm(padpos[1]-padpos[0])*1000-50)<.35
        assert all(len(history) >= 8 for history in observed.values()),observed
        force=[float(np.median(history[-12:])) for history in observed.values()]
        assert min(force)>previous+3,(force,previous)
        assert all(abs(f-result["nominal_force_per_jaw_n"])<10 for f in force), (force,result)
        previous=max(force)
        print("CONTACT_OK",percent,[round(f,2) for f in force],flush=True)
    tool_index=links.index(f"{ARM}/LB80_ToolSide")
    assert np.isfinite(robot.get_link_incoming_joint_force()[0,tool_index]).all()
    timeline.stop()
    app.update()
    print("AG105_VERIFIED",flush=True)
except Exception:
    import traceback
    traceback.print_exc()
    raise
finally:
    app.close()
