"""Isaac Sim 5.1 collector. Run ./run_g6_live.sh --vla-check from the bench."""
from dataclasses import asdict
import gc
import json
import os
from pathlib import Path
import time

import numpy as np
import omni.physx
import omni.replicator.core as rep
from pxr import Gf, Usd

from handoff import Handoff
from plush import LINKS
from workcell_cameras import CAMERAS
from yellow_toy import TOY, X, Y
from .tasks import tasks, trajectory

ROOT = Path(__file__).resolve().parent / "data"
VIEWS = ("Overhead", "Left wrist", "Right wrist")
WIDTH, HEIGHT = 256, 160
STEPS = 540


class Expert(Handoff):
    def __init__(self, ctrl, task):
        super().__init__(ctrl)
        self.task = task
        self.ctrl.mode = "pick"

    def control_point(self):
        q, gaps, self.phase = trajectory(self.task, self.time)
        self.ctrl.goal[:] = q
        return gaps


class Cameras:
    def __init__(self):
        rep.orchestrator.set_capture_on_play(True)
        self.products, self.rgb = [], []
        for view in VIEWS:
            product = rep.create.render_product(CAMERAS[view], (WIDTH, HEIGHT))
            annotator = rep.AnnotatorRegistry.get_annotator("rgb")
            annotator.attach(product)
            self.products.append(product)
            self.rgb.append(annotator)

    def read(self):
        data = np.stack([a.get_data()[:, :, :3] for a in self.rgb])
        if data.shape != (3, HEIGHT, WIDTH, 3) or data.dtype != np.uint8:
            raise RuntimeError(f"Bad RGB shape or dtype {data.shape}, {data.dtype}")
        return data

    def close(self):
        for a, product in zip(self.rgb, self.products):
            a.detach(product)
        for product in self.products:
            product.destroy()


def spawn(stage, rest, task):
    # Move the central mass and all four spring-mounted links by the same amount.
    dx, dy = task.start[0]-X, task.start[1]-Y
    # The session layer would mask PhysX write-back to the root. This layer
    # stays in memory (the scene files are mounted read-only, never saved).
    with Usd.EditContext(stage, stage.GetRootLayer()):
        for path, p in rest.items():
            stage.GetPrimAtPath(path).GetAttribute("xformOp:translate").Set(p+Gf.Vec3d(dx, dy, 0))


def observed(pick):
    obj, _, gap = pick.observation()
    q = np.stack([arm.actual() for arm in pick.ctrl.arms])
    return np.column_stack((q, gap*1000)).flatten(), obj


def run_episode(sim, loop, task, cameras, folder):
    ctrl = loop.ctrl
    loop.pick = pick = Expert(ctrl, task)
    frames = np.lib.format.open_memmap(folder/"rgb.npy", mode="w+", dtype=np.uint8,
                                     shape=(STEPS, 3, HEIGHT, WIDTH, 3))
    rows, phases = [], []
    try:
        for i in range(STEPS):
            state, obj = observed(pick)
            visual_pos = loop.skin.stage.GetPrimAtPath(TOY).GetAttribute("xformOp:translate").Get()
            if np.linalg.norm(np.array(visual_pos)-obj[:3]) > .001:
                raise RuntimeError(f"Render/physics mismatch {visual_pos} vs {obj[:3]}")
            frames[i] = cameras.read()
            compression = pick.compression()*1000
            force = np.linalg.norm(pick.impulses, axis=2).flatten()/ctrl.physics_dt
            if i % 180 == 0:
                print("VLA_STEP", task.episode, i, obj[:3].round(4), frames[i].mean((1,2,3)).round(1), flush=True)
            for _ in range(sim.RENDER_HZ // sim.CONTROL_HZ):
                loop.update()
                if pick.failed:
                    raise ValueError("Right grip not confirmed")
            # The new waypoint was issued one period after the observation.
            action = np.column_stack((ctrl.end, [s[1]*1000 for s in ctrl.gap_segments])).flatten()
            rows.append((state, action, obj, compression, force))
            phases.append(pick.phase)
        frames.flush()
        for v in range(3):
            sample = frames[::30, v].astype(float)
            if sample.std() < 5 or np.max(np.abs(np.diff(sample, axis=0)).mean((1,2,3))) < 1:
                raise RuntimeError(f"Blank or frozen camera {VIEWS[v]}")
        state, action, obj, compression, force = map(np.stack, zip(*rows))
        final, _, gap = pick.observation()
        error = np.linalg.norm(final[:3]-[*task.goal,.8])*1000
        if not (pick.transferred and min(obj[240:403, 2]) > .9 and abs(final[6]) > .95
                and min(gap)>.14 and error < 5. and np.linalg.norm(obj[0,:2]-task.start)<.001
                and np.all(np.median(force[202:280,:2],axis=0)>1)
                and np.all(np.median(force[358:440,2:],axis=0)>1)
                and np.max(abs(compression[-1]))<.1):
            raise ValueError(f"missed placement or contacts {error:.3f} mm, {final}, {pick.counts}")
        assert ctrl.control_points == STEPS and ctrl.physics_steps == STEPS*12
        assert np.isfinite(np.hstack([state, action, obj, compression, force])).all()
        np.savez(folder/"signals.npz", time_s=np.arange(STEPS)/sim.CONTROL_HZ,
                 state=state.astype('f'), action=action.astype('f'), phase=phases,
                 pose=obj, compression_mm=compression.astype('f'), force_N=force.astype('f'))
        return dict(asdict(task), fps=sim.CONTROL_HZ, steps=STEPS, physics_hz=sim.PHYSICS_HZ,
                    grip_percent=sim.GRIP_PERCENT, cameras=VIEWS, placement_error_mm=float(error),
                    shared_steps=int(pick.both), contacts=pick.counts.tolist(), success=True)
    finally:
        pick.events = None
        loop.pick = None
        del frames


def collect(sim, stage, timeline):
    policy = None
    if sim.ACTION == "vla-rollout":
        from .rollout import run_policy, get_model
        policy = "visual" if os.getenv("CGXI_POLICY") == "visual" else get_model()
    ids = os.getenv("CGXI_EPISODES")
    wanted = {int(x) for x in ids.split(",")} if ids else {
        t.episode for t in tasks() if policy is None or t.split == "val"}
    assert wanted and wanted <= set(range(20))
    if policy is None:
        for task in tasks():
            folder = ROOT/f"episode_{task.episode:02d}"
            done = folder/"episode.json"
            if task.episode in wanted and done.exists():
                record = json.loads(done.read_text())
                if not (record.get("success") and all(record.get(k) == v for k, v in
                        json.loads(json.dumps(asdict(task))).items()) and
                        all((folder/n).is_file() for n in ("rgb.npy","signals.npz"))):
                    raise RuntimeError(f"Existing demonstration does not match {task.episode}: {folder}")
                wanted.remove(task.episode)
        if not wanted:
            print("VLA_READY All requested episodes already collected",flush=True)
            return
    rest = {path: stage.GetPrimAtPath(path).GetAttribute("xformOp:translate").Get()
            for path in [TOY, *LINKS]}
    cameras = None if policy == "visual" else Cameras()
    failures = []
    try:
        for task in tasks():
            folder = ROOT/f"episode_{task.episode:02d}"
            done = folder/"episode.json"
            if task.episode not in wanted:
                continue
            start = time.monotonic()
            if policy is None:
                folder.mkdir(exist_ok=True)
            spawn(stage, rest, task)
            timeline.play()
            for _ in range(14):
                sim.app.update()
            for _ in range(240):
                if cameras is None or all(a.get_data().shape[:2] == (HEIGHT, WIDTH) for a in cameras.rgb):
                    break
                sim.app.update()
            else:
                raise RuntimeError("Cameras did not produce synchronized RGB")
            loop = sim.PhysicsLoop(sim.Controller())
            sub = omni.physx.get_physx_interface().subscribe_physics_on_step_events(
                loop.before_step, pre_step=True, order=0)
            try:
                if policy is not None:
                    run_policy(sim, loop, task, cameras, policy)
                    continue
                meta = run_episode(sim, loop, task, cameras, folder)
                done.write_text(json.dumps(meta, ensure_ascii=False, indent=2)+"\n")
                print("VLA_OK", task.episode, round(meta["placement_error_mm"],3),
                      "mm", round(time.monotonic()-start,1), "s", flush=True)
            except ValueError as exc:
                failures.append(task.episode)
                print("VLA_FAILED", task.episode, exc, flush=True)
            finally:
                sub = None
                loop.skin.update(np.zeros(4))
                loop.ctrl = None
                del loop
                timeline.stop()
                for _ in range(5):
                    sim.app.update()
                gc.collect()
    finally:
        if cameras is not None:
            cameras.close()
    if failures:
        raise RuntimeError(f"Failed trajectories {failures}")


