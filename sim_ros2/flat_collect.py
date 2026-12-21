"""Record one isolated Isaac demonstration. Preserve the two-view training layout."""
import json

import numpy as np
import omni.replicator.core as rep
from pxr import UsdGeom

import g6_live as sim
from sim_ros2 import flat_toy as toy, wrist_rgb
from workcell_cameras import CAMERAS

OFFSETS_MM = ((0, 0), (-10, 0), (10, 0), (0, -10), (0, 10))
VIEWS = ("Overhead", "Right wrist", "Gripper side")
PATHS = (CAMERAS["Overhead"], CAMERAS["Right wrist"], "/World/FlatPickSide")
W, H = 256, 160


class Recorder:
    def __init__(self, case):
        self.case = case
        self.start = toy.START + np.array(OFFSETS_MM[case]) * .001
        self.cams = []
        self.rows = []
        self.sensor = wrist_rgb.Sensor()

    def setup(self, stage, update_camera):
        self.stage = stage
        self.update_camera = update_camera
        rep.orchestrator.set_capture_on_play(True)
        for path in PATHS:
            camera = UsdGeom.Camera.Get(stage, path)
            if not camera:
                raise RuntimeError(f"Missing camera {path}")
            size = (W, H)
            if path == CAMERAS["Right wrist"]:
                path = wrist_rgb.render_camera(stage, path)
                size = wrist_rgb.SOURCE
            product = rep.create.render_product(path, size)
            rgb = rep.AnnotatorRegistry.get_annotator("rgb")
            rgb.attach(product)
            self.cams.append((camera, product, rgb))

    def begin(self, out, steps):
        self.out = out
        self.rgb = np.lib.format.open_memmap(out/"rgb.npy", "w+", np.uint8, (steps, 2, H, W, 3))
        self.side = np.lib.format.open_memmap(out/"side_rgb.npy", "w+", np.uint8, (steps, H, W, 3))
        if sim.RENDER_HZ % wrist_rgb.FPS or steps*wrist_rgb.FPS % sim.CONTROL_HZ:
            raise ValueError("Wrist and simulation clocks are incompatible")
        count = steps*wrist_rgb.FPS//sim.CONTROL_HZ
        self.native = np.lib.format.open_memmap(out/"wrist_rgb.npy", "w+", np.uint8,
                                               (count, *wrist_rgb.SIZE[::-1], 3))
        self.wrist_count = 0

    def render_tick(self, ctrl, obj):
        # Two independent clocks on the 60 Hz render grid. The 20 Hz training
        # view uses the precise observation time even between 30 Hz frames.
        tick = ctrl.physics_steps
        sensor = tick % (sim.PHYSICS_HZ//wrist_rgb.FPS) == 0
        policy = tick % sim.STEPS_PER_POINT == 0
        if not (sensor or policy):
            return
        image = self.sensor.read(self.cams[1][2].get_data(), meter=sensor)
        if np.ptp(image) < 16:
            raise RuntimeError(f"Blank D455 frame at step {tick}")
        if sensor:
            if self.wrist_count * sim.PHYSICS_HZ != tick * wrist_rgb.FPS:
                raise RuntimeError("D455 timestamp mismatch")
            self.native[self.wrist_count] = image
            self.wrist_count += 1
        if policy:
            self.sample(ctrl, obj, image)

    def sample(self, ctrl, obj, wrist):
        # Read before stepping. The incoming action is issued 12 substeps later.
        i = len(self.rows)
        if ctrl.control_points != i or ctrl.physics_steps != i * sim.STEPS_PER_POINT:
            raise RuntimeError("Camera/control clock mismatch")
        cache = UsdGeom.XformCache()
        transforms = []
        for j, (cam, _, rgb) in enumerate(self.cams):
            transforms.append(np.asarray(cache.GetLocalToWorldTransform(cam.GetPrim())).T.copy())
            if j == 1:
                self.rgb[i, j] = wrist_rgb.training_rgb(wrist, (W, H))
                continue
            pixels = rgb.get_data()
            if pixels.shape != (H, W, 4) or pixels.dtype != np.uint8 or np.ptp(pixels[:, :, :3]) < 16:
                raise RuntimeError(f"Invalid RGB {VIEWS[j]} at {i}: {pixels.shape}")
            if j < 2:
                self.rgb[i, j] = pixels[:, :, :3]
            else:
                self.side[i] = pixels[:, :, :3]
        pose = obj.body.get_root_transforms()[0].copy()
        visual = cache.GetLocalToWorldTransform(self.stage.GetPrimAtPath(toy.TOY)).ExtractTranslation()
        if np.linalg.norm(pose[:3] - np.array(visual)) > .001:
            raise RuntimeError("Toy USD/PhysX pose mismatch")
        state = ctrl.observe()
        tick = ctrl.physics_steps
        self.rows.append((state, pose, obj.compression()*1000, tick-np.array(obj.seen) <= 4,
                          tick-obj.table_tick <= 4, transforms, ctrl.clearance[0]*1000))
        if i % 100 == 0:
            print("FLAT_SAMPLE", self.case, i, ctrl.physics_steps, flush=True)

    def finish(self, ctrl, obj, result):
        self.rgb.flush()
        self.side.flush()
        self.native.flush()
        if self.wrist_count != len(self.native):
            raise RuntimeError("Incomplete D455 video")
        n = len(self.rows)
        trace = [json.loads(s) for s in (self.out/(ctrl.session+".jsonl")).read_text().splitlines()]
        if n != len(trace) or n != result["points"] or ctrl.blocked is not None:
            raise RuntimeError("Incomplete demonstration")
        state, pose, compression, touch, table, transforms, clearance = map(np.stack, zip(*self.rows))
        action = np.array([r["received_deg_m"][0] for r in trace])
        action[:, 6] *= 1000
        phase = np.array([r["pico"]["phase"] for r in trace])
        for i, r in enumerate(trace):
            if r["tick"] != i or r["physics_step"] != 12*(i+1) or r["session"] != ctrl.session:
                raise RuntimeError("Bad ROS sequence")
            feedback = r["feedback"][0]
            np.testing.assert_allclose(state[i], [*feedback["q_deg"], feedback["gap_mm"]], atol=1e-6, rtol=0)
        for j, view in enumerate((self.rgb[:, 0], self.rgb[:, 1], self.side)):
            if np.max(abs(np.diff(view[::20].astype(float), axis=0)).mean(axis=(1,2,3))) < 1.:
                raise RuntimeError(f"Frozen RGB {VIEWS[j]}")
        if not (touch[phase=="carry"].all() and not table[phase=="carry"].any()
                and table[-10:].all() and not touch[-10:].any() and clearance.min() > 10
                and np.isfinite(np.column_stack((state, action, pose, compression,
                                                  transforms.reshape(n, -1), clearance))).all()):
            raise RuntimeError("Bad contacts or feedback")
        t = np.arange(n) / sim.CONTROL_HZ
        np.savez_compressed(self.out/"signals.npz", time_s=t, issue_s=t+sim.CONTROL_PERIOD,
                            wrist_time_s=np.arange(self.wrist_count)/wrist_rgb.FPS,
                            state=state.astype("f"), action=action.astype("f"), phase=phase,
                            pose=pose, touch=touch, table_touch=table, contact_valid=t>0,
                            compression_mm=compression.astype("f"), clearance_mm=clearance,
                            camera_to_world=transforms, final=obj.body.get_root_transforms()[0],
                            final_gap=ctrl.read_arm(ctrl.arms[0])["gap_mm"]*.001)
        meta = dict(result, id=self.case, steps=n, offset_mm=OFFSETS_MM[self.case],
                    source="Isaac Sim", arm="right", fps=sim.CONTROL_HZ, physics_hz=sim.PHYSICS_HZ,
                    render_hz=sim.RENDER_HZ, grip_percent=sim.GRIP_PERCENT, views=VIEWS[:2],
                    side_view=VIEWS[2], camera_paths=PATHS, resolution_wh=[W, H],
                    wrist_rgb=wrist_rgb.metadata(), wrist_frames=self.wrist_count,
                    task="Pick up the tilted yellow plush and place it 30 cm to the right.",
                    goal=(self.start+toy.SHIFT).tolist(), success=True)
        (self.out/"episode.json").write_text(json.dumps(meta, indent=2, allow_nan=False)+"\n")
        print("FLAT_COLLECT_OK", self.case, n, flush=True)

    # Each case runs in a fresh Kit process. Keep the shared annotator graph
    # alive until SimulationApp.close() tears down Replicator.
