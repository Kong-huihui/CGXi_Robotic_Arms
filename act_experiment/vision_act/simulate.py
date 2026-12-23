"""Dedicated data collector and held-out position test. All motion runs inside Isaac Sim."""
from dataclasses import replace
import gc
import json
import os
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "live_act"))
from live import sim, carb, np, omni, contact_monitor, Placement, PolicyDriver, Cameras, observed, Client
from vla.collect import Expert
from positions import TRAIN, TEST, task_for
from episodes import summarize
import motion

MODE = os.environ["POSITION_MODE"]
COLLECT = MODE == "collect"
DEST = ROOT / "data" if COLLECT else ROOT / os.environ["POSITION_RESULTS"] / "test"


class SideExpert(PolicyDriver):
    def control_point(self):
        angles, gaps, self.phase, _ = motion.waypoint(self.start, self.time)
        self.ctrl.goal[:] = angles
        return gaps


def episode(loop, task, side, cams, client, folder):
    if COLLECT:
        if side:
            driver = SideExpert(loop.ctrl)
            driver.start = task.start
        else:
            driver = Expert(loop.ctrl, task)
        images = np.lib.format.open_memmap(folder / "rgb.npy", mode="w+", dtype="u1",
                  shape=(680 if side else 540, 3, 160, 256, 3))
    else:
        client.proc.stdin.write(b"R")
        client.proc.stdin.flush()
        driver = PolicyDriver(loop.ctrl)
    loop.pick = driver
    driver.events = None
    driver.events = contact_monitor(driver, side)
    rows, phases = [], []
    ctrl = loop.ctrl
    try:
        for i in range(680 if side else 540):
            state,obj = observed(driver)
            rgb = cams.read()
            if COLLECT:
                images[i] = rgb
            else:
                driver.command = client.predict(state, rgb)
            touch = driver.time - driver.seen < .065
            compression = driver.compression()*1000
            force = np.linalg.norm(driver.impulses, axis=2).flatten()/ctrl.physics_dt
            for _ in range(3):
                loop.update()
                if COLLECT and driver.failed:
                    raise ValueError("Grasp not confirmed")
            action = np.column_stack((ctrl.end, [p[1]*1000 for p in ctrl.gap_segments])).flatten()
            rows.append((state,action,obj,touch,compression,force,action if COLLECT else driver.command))
            phases.append(driver.phase)
            if i % 200 == 0:
                print("STEP",task.episode,i,obj[:3].round(4),flush=True)
            if obj[2] < .70:
                break
        state,action,pose,touch,compression,force,pred = map(np.stack,zip(*rows))
        final,_,gap = driver.observation()
        assert ctrl.control_points == len(rows) and ctrl.physics_steps == len(rows)*12
        assert np.isfinite(np.hstack((state,action,pose,compression,force,pred))).all()
        # The original scorer uses ids below 20 for the upright pose.
        score = summarize(task if side else replace(task,episode=0),pose,touch,final,gap)
        score.update(episode=task.episode,split=task.split,instruction=task.instruction,
                     cameras=["Overhead","Left wrist","Right wrist"])
        if COLLECT:
            if not score["success"] or len(rows) != len(images):
                raise ValueError(f"Rejected demonstration {score}")
            for v in range(3):
                sample = images[::30,v].astype(float)
                assert sample.std() > 5 and np.max(np.abs(np.diff(sample,axis=0)).mean((1,2,3))) > 1
            images.flush()
        np.savez_compressed(folder/"signals.npz",state=state.astype("f"),action=action.astype("f"),
              pose=pose,time_s=np.arange(len(rows))/20,phase=phases,touch=touch,force_N=force.astype("f"),
              compression_mm=compression.astype("f"),final=final,final_gap=gap,prediction=pred)
        (folder/"episode.json").write_text(json.dumps(score,ensure_ascii=False,indent=2)+"\n")
        print("RESULT",json.dumps(score,ensure_ascii=False),flush=True)
    finally:
        driver.events = None
        loop.pick = None


def main():
    selection = TRAIN if COLLECT else TEST
    ids = [int(i) for i in os.environ["POSITION_IDS"].split(",") if i] or list(selection)
    assert set(ids) <= set(selection)
    assert (sim.CONTROL_HZ,sim.PHYSICS_HZ,sim.RENDER_HZ,sim.GRIP_PERCENT) == (20,240,60,20)
    ctx = sim.omni.usd.get_context()
    assert ctx.open_stage(str(sim.SCENE))
    stage = ctx.get_stage()
    timeline = sim.omni.timeline.get_timeline_interface()
    timeline.set_end_time(86400.)
    carb.settings.get_settings().set_bool("/physics/disableContactProcessing",False)
    sim.configure_timing(stage,timeline)
    place = Placement(stage)
    cams = Cameras()
    client = None if COLLECT else Client()
    failed = []
    for idx in ids:
        task,side = task_for(idx)
        folder = DEST / f"episode_{idx:02d}"
        if COLLECT and (folder/"episode.json").exists():
            meta = json.loads((folder/"episode.json").read_text())
            assert meta["start"] == list(task.start) and meta["side"] == side and meta["success"]
            continue
        folder.mkdir(parents=True, exist_ok=True)
        place.edit([task.start[0]*1000,task.start[1]*1000,0,0,-90 if side else 0,0])
        place.commit_for_physics()
        timeline.play()
        for _ in range(40 if side else 14):
            sim.app.update()
        for attempt in range(8000):
            if all(a.get_data().shape[:2] == (160,256) for a in cams.rgb):
                break
            if attempt%1000 == 0: print("CAMERA_WAIT",attempt)
            sim.app.update()
        else:
            raise RuntimeError("Missing RGB frames")
        loop = sim.PhysicsLoop(sim.Controller())
        sub = omni.physx.get_physx_interface().subscribe_physics_on_step_events(
            loop.before_step,pre_step=True,order=0)
        try:
            episode(loop,task,side,cams,client,folder)
        except ValueError as exc:
            if not COLLECT: raise
            print("REJECTED",idx,exc,flush=True)
            failed.append(idx)
        finally:
            sub = None
            loop.skin.update(np.zeros(4))
            loop.ctrl = None
            del loop
            timeline.stop()
            for _ in range(5): sim.app.update()
            gc.collect()
    if client: client.close()
    cams.close()
    if failed: raise RuntimeError(f"Rejected {failed}")
    print("COMPLETE",MODE,ids,flush=True)


try:
    main()
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sim.app.close()
