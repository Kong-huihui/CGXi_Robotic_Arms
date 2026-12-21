"""Official Fast-RUA Python tools on the C6 controller, with local SAM3."""
from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
import json
import os
from pathlib import Path
from queue import Queue, Empty
import re
import subprocess
import signal
import sys
import tempfile
from threading import Lock, Thread
import time
from types import SimpleNamespace

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

from harness_vision import Sam
from block_depth import is_block, project_top, top_surface
from real_scene import NORMAL, PLANE_MM, REFERENCE_PIXEL, REFERENCE_XY, rays
from real_task import ROOT, BASE, WORK, camera, emit, frames, lock, run_child, snapshot, stop
from rua_harness.benches.armhost import ArmHost, point_of
from rua_harness.benches import results as R
from rua_harness.robot import results as RR
from rua_harness.benches.pose import rotation_of, angles_of, turn_deg
from rua_harness.errors import Refused
from rua_harness.kernel.host import CallFailed, Kernel, Stop
from rua_harness.runtime.episode import TOOLS
from rua_harness.runtime.llm import GatewayError
from rua_harness.vision.cameras import Camera
from rua_harness.vision.rgbd import DepthScene, DepthView, SAME_M, TEXT_MIN_SCORE, _Candidate
from rua_harness.vision.matching import parts
from harness_sim import DFlashClient

import real_task
import base64
from io import BytesIO
from PIL import Image

CAMERAS=("over_shoulder","wrist")
W=ROOT/".isaacsim-local/fast-rua"


def beam_extrinsic(lens):
    """Camera-to-world from the measured table plane and bench calibration."""
    def at(pixel,h):
        ray=rays(lens,*pixel)
        return ray*((PLANE_MM-h)/(ray@NORMAL))
    axis=at((240,143),0)-at((610,142),0)
    axis-=NORMAL*(axis@NORMAL)
    axis/=np.linalg.norm(axis)
    transverse=np.cross(-NORMAL,axis)
    rotation=np.stack([axis,transverse,-NORMAL])
    anchor=at(REFERENCE_PIXEL,80)
    translation=np.r_[REFERENCE_XY,880.]-rotation@anchor
    result=np.eye(4)
    result[:3,:3]=rotation
    result[:3,3]=translation/1000
    return result


@lru_cache(maxsize=4)
def rectification(width, height, fx, fy, cx, cy, coefficients):
    k = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1.]])
    return k, *cv2.initUndistortRectifyMap(k, np.array(coefficients), None, k,
                                           (width, height), cv2.CV_32FC1)


def camera_view(name, frame, state, step):
    intrinsic=frame["lens"]
    image=frame["rgb"]
    height,width=image.shape[:2]
    k,mx,my = rectification(width, height, intrinsic["fx"], intrinsic["fy"],
                            intrinsic["cx"], intrinsic["cy"], tuple(intrinsic["coefficients"]))
    rgb=cv2.remap(image,mx,my,cv2.INTER_LINEAR)
    raw=frame.get("depth")
    depth=np.zeros((height,width),np.float32) if raw is None else cv2.remap(
        np.nan_to_num(raw/1000,nan=0).astype(np.float32),mx,my,cv2.INTER_NEAREST)
    if name=="over_shoulder":
        cam=Camera.from_cv(name,k,beam_extrinsic(intrinsic),width,height)
    else:
        mount=np.array(json.loads((ROOT/"sim_ros2/preview/soft_side_pick/wrist-check.json").read_text())["camera_to_link6"])
        transform=np.array(state["link6"])@mount
        cam=Camera(name,k[0,0],transform,width,height,k=k)
    view=DepthView(name,rgb,depth,cam,np.zeros(depth.shape,bool),step=step,
                   frame_id=f"{name}@{frame['time']}")
    view.captured_at=frame["time"]
    return view


def square_top_face(points, closing_yaw):
    """Fit the top footprint separately from the full visible point cloud."""
    surface = top_surface(points)[:, :2]
    if len(surface) < 60:
        return None
    xy = surface[::max(1, len(surface) // 4000)]
    # PCA cannot resolve a square's orientation. Fit a rotated bounding
    # rectangle on the top face using robust projected extents.
    best = None
    areas = []
    for degree in range(90):
        angle = np.radians(degree)
        axes = np.array([[np.cos(angle), -np.sin(angle)],
                         [np.sin(angle), np.cos(angle)]])
        projected = xy @ axes
        low, high = np.percentile(projected, [1, 99], axis=0)
        span = high - low
        area = float(np.prod(span))
        areas.append(area)
        if best is None or area < best[0]:
            best = area, axes, span, (low + high) / 2
    area, axes, span, mid = best
    # An incomplete outline or round, directionless footprint gives no
    # useful face orientation. Let the model seek another view.
    if min(span) <= .015 or max(span) / min(span) > 1.4 or max(areas) < area * 1.12:
        return None
    yaws = [closing_yaw(axes[:, axis]) for axis in range(2)]
    return SimpleNamespace(xy=tuple(round(float(v), 4) for v in mid @ axes.T),
                           span=span, yaws=sorted(yaws, key=abs))


def square_grasp_yaws(points, closing_yaw):
    face = square_top_face(points, closing_yaw)
    return face.yaws if face else None


class C6DepthScene(DepthScene):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.latest_measurements = {}
        self._mask_owner = {}
        self._observing = None
        self._proposals = None

    def views(self, cams):
        # Use one RGB-D pair throughout a multi-camera measurement.
        return self._observing if self._observing is not None else super().views(cams)

    def _measure_masks(self, target, cams):
        masks = [target] if isinstance(target, RR.Mask) else target
        pairs = [self.known(m) for m in masks]
        def current(mask, view):
            latest = self._observing.get(mask.cam)
            return latest is view or (latest is not None and mask.frame_id
                                      and mask.frame_id == latest.frame_id and mask.seq == latest.step)
        if all(current(m, v) for m, v in pairs):
            return super().measure(target, cams=cams)
        # A mask is tied to the original depth map. Use it for identity only.
        for mask, _ in pairs:
            prior = self.records.get(self._mask_owner.get(mask.id))
            if prior is not None:
                return super().measure(prior.thing, cams=cams)
        mask, view = next(((m, v) for m, v in pairs if m.prompt.get("text")), pairs[0])
        points = view.points(mask.pixels)
        near = np.median(points, axis=0) if len(points) else None
        text = mask.prompt.get("text")
        if text:
            return self._by_words(text, self._cams(cams), near=near)
        if near is not None:
            return self._by_place(near, self._cams(cams), mask.label, keep_id=None)
        return RR.Thing(0, mask.label, False, why_missing="old outline has no depth; find it in the current view")

    def measure(self, target, *, cams="auto"):
        allowed = self._cams(cams)
        self._observing = super().views(self.cams)
        self._proposals = {} if all(c in allowed and c in self._observing for c in CAMERAS) else None
        try:
            if isinstance(target, RR.Mask) or (isinstance(target, (list, tuple)) and target
                                               and all(isinstance(m, RR.Mask) for m in target)):
                thing = self._measure_masks(target, allowed)
            else:
                if isinstance(target, RR.Thing) and target.id in self.records:
                    target = self.records[target.id].thing
                thing = super().measure(target, cams=allowed)
        finally:
            self._observing = None
            self._proposals = None
        if thing.found:
            hand = self.hands.get(self.by_hand.get(thing.id))
            if thing.id in self.carried and hand is not None:
                # Also rebase a fresh measurement made from a stale text/point prompt.
                self.carried[thing.id] = np.asarray(hand(), float).copy()
            self._mask_owner = {i: owner for i, owner in self._mask_owner.items() if i in self.masks}
            self._mask_owner.update((m.id, thing.id) for m in thing.masks.values())
        self.latest_measurements.pop(thing.label, None)
        key = thing.id if thing.found else thing.label
        previous = self.latest_measurements.pop(key, None)
        if (previous and thing.found and previous.step != thing.step
                and re.search(r"\b(box|tray|bin)\b|盒", thing.label, re.I)):
            dx, dy = np.rint(1000 * np.subtract(thing.center[:2], previous.center[:2]))
            if dx or dy:
                thing.center_update = (f"Center estimate changed by ({dx:+.0f}, {dy:+.0f}) mm in XY. "
                                       "Check occlusion and align above the opening before descending.")
                thing.notes.insert(0, thing.center_update)
        self.latest_measurements[key] = thing
        return thing

    def _instances(self, view, segments):
        # Keep the RGB outlines for this call only. The upstream 3-D matcher
        # discards an outline with no depth or groups it as a second object.
        if self._proposals is not None:
            self._proposals[view.cam] = segments
        return super()._instances(view, segments)

    def _block_pair(self, cands, text):
        by_cam = {c.view.cam: c for c in cands}
        choices = {}
        for name in CAMERAS:
            if name in by_cam:
                choices[name] = [by_cam[name]]
            elif text:
                view = self._observing[name]
                segments = self._proposals.get(name)
                if segments is None:
                    segments = self.segment(view, text=text)
                choices[name] = [_Candidate(view, parts(s.mask), float(s.score))
                                 for s in segments if s.score >= TEXT_MIN_SCORE]
            else:
                return None
        matches = []
        for beam in choices["over_shoulder"]:
            if not len(beam.points):
                beam.points = beam.view.points(beam.pixels)
            if not len(beam.points):
                continue
            for wrist in choices["wrist"]:
                estimate = project_top(beam, wrist)
                if estimate is not None:
                    matches.append((beam, wrist, estimate))
        return matches[0] if len(matches) == 1 else None

    def _from_candidates(self, cands, label, *, text=None, masks, notes=None, keep_id=None):
        pair = None
        if self._proposals is not None and is_block(label) and not self.carried:
            pair = self._block_pair(cands, text)
        if pair is None:
            return super()._from_candidates(cands, label, text=text, masks=masks,
                                            notes=notes, keep_id=keep_id)
        beam, wrist, (estimate, estimates) = pair
        masks = dict(masks)
        for c in (beam, wrist):
            if c.view.cam not in masks:
                masks[c.view.cam] = self.register(c.view, c.pixels, label, c.score, {"text": text})
        # A projected pixel is not another independent observation. With
        # sparse wrist depth, use the measured beam cloud for dimensions.
        raw = estimate["raw_fraction"]
        sources = [beam] if raw < .5 else cands
        # If both detectors saw just one object and depth grouping alone split
        # them, that second observation no longer represents another instance.
        if len(cands) == 1 and all(len(self._proposals.get(c, [])) == 1 for c in CAMERAS):
            notes = [n for n in notes or [] if not n.startswith(f"other '{label}' seen:")]
        thing = super()._from_candidates(sources, label, text=text, masks=masks,
                                        notes=notes, keep_id=keep_id)
        estimate["geometry"] = sources[0].view.cam if len(sources) == 1 else "both"
        thing.wrist_depth = estimate
        thing.wrist_estimates_m = estimates
        thing.notes = [n.replace("seen by ", "dimensions measured by ", 1)
                       if n.startswith("seen by ") else n for n in thing.notes]
        gap = estimate["median_gap_mm"]
        thing.notes.insert(0, f"Dimensions from {estimate['geometry']}. Wrist raw {raw:.0%}, "
                           f"{estimate['coverage']:.0%} with level top projection. "
                           f"Missing pixel {estimate['pixel']} estimated {estimate['estimated_m']:.3f} m "
                           f"from over_shoulder (not a grasp center)."
                           + (f" Median depth disagreement {gap:.0f} mm." if gap is not None else ""))
        return thing

    def current(self, thing):
        rec = self.records.get(thing.id)
        if rec is None:
            return thing
        measured = rec.thing
        held = thing.id in self.carried
        if not held and rec.moved is None:
            return measured
        centre = self._place(thing.id, rec)
        dz = float(centre[2]) - measured.center[2]
        status = "held" if held else "released"
        tracked = replace(measured, center_xyz=tuple(round(float(v),4) for v in centre),
                          top=round(measured.top+dz,4), on=status,
                          on_z=None if held or measured.on_z is None else round(measured.on_z+dz,4),
                          grip_yaw=None, views=[], masks={}, frame_ids={}, err_mm=None,
                          warning=f"{status}, tracked pose; remeasure to verify", notes=[])
        tracked.top_xy = None
        return tracked

    def things(self):
        return [self.current(t) for t in self.latest_measurements.values() if t.found]

    def current_measurements(self):
        """Compact persistent object evidence, including measured-vs-carried provenance."""
        lines = []
        for thing in self.latest_measurements.values():
            label = f"{thing.label} #{thing.id}" if thing.found else thing.label
            if not thing.found:
                lines.append(f"{label}: last measurement not found")
                continue
            rec = self.records.get(thing.id)
            if rec is None:
                continue
            predicted = self._place(thing.id, rec)
            if predicted is None:
                continue
            centre = tuple(round(float(v), 3) for v in predicted)
            if thing.id in self.carried:
                lines.append(f"{label}: held, tracked center {centre}; verify visually")
            elif rec.moved is not None:
                lines.append(f"{label}: released at tracked center {centre}; remeasure to verify")
            else:
                face = f"top face XY {thing.top_xy}, " if getattr(thing, "top_xy", None) else ""
                source = getattr(thing, "wrist_depth", {}).get("geometry")
                provenance = f", dimensions from {source}" if source else ""
                lines.append(f"{label}: {face}last visual center {centre}, top z={thing.top}, "
                             f"bottom z={thing.on_z}, measured at step {thing.step}{provenance} "
                             + getattr(thing, "center_update", ""))
        return "\n".join(lines[-8:])

    @staticmethod
    def _distinct_in_frame(old, new):
        for cam in old.masks.keys() & new.masks.keys():
            a, b = old.masks[cam], new.masks[cam]
            if a.frame_id and a.frame_id == b.frame_id and not np.any(a.pixels & b.pixels):
                return True
        return False

    def _thing(self, pts, label, masks, cands, notes, keep_id):
        thing = super()._thing(pts, label, masks, cands, notes, keep_id)
        if keep_id is None:
            # Reuse the harness's existing identity radius in tracked world space.
            matches = [(np.linalg.norm(self._place(i, rec) - thing.center), i)
                       for i, rec in self.records.items() if rec.thing.label == label
                       and not self._distinct_in_frame(rec.thing, thing)]
            if matches:
                distance, nearest = min(matches)
                if distance <= SAME_M:
                    thing.id = nearest
        if not is_block(label):
            return thing
        face = square_top_face(pts, self.closing_yaw)
        thing.top_xy = face.xy if face else None
        if face:
            yaws = face.yaws
            thing.grip_yaw = yaws[0]
            thing.round = False
            thing.notes.insert(0,
                f"Square top face measured at top_xy={face.xy}, span "
                f"{face.span[0]:.3f} × {face.span[1]:.3f} m. "
                f"Candidate grip yaw {yaws[0]:.1f} or {yaws[1]:.1f} degrees.")
        else:
            thing.round = False
            thing.grip_yaw = None
            thing.notes.append("Block face direction uncertain: inspect the outline or another view; "
                               "a square block needs jaws aligned with its faces.")
        return thing


class LocalSAM(Sam):
    """Serialize local GPU SAM3 calls made by the official multi-view measurer."""
    def __init__(self):
        import torch
        super().__init__("cuda")
        self.segment_lock=Lock()
        self.bf16 = torch.cuda.is_bf16_supported() and os.getenv("RUA_SAM_FP32") != "1"

    def segment(self,*args,**kwargs):
        import torch
        # Autocast is thread-local. Keep the point/box tracker at its native precision.
        with self.segment_lock, torch.autocast("cuda", dtype=torch.bfloat16,
                                              enabled=self.bf16 and kwargs.get("text") is not None):
            return super().segment(*args,**kwargs)


class PrimitiveClient:
    """Own one C6 connection pair throughout an agent episode."""
    def __init__(self,mode="session"):
        self.job=Path(tempfile.mkdtemp(prefix="rua-primitive.",dir=WORK))
        self.queue=Queue()
        self.next_id=0
        self.ready=False
        self.failure = ""
        self.process=subprocess.Popen(
            ["bash",str(BASE/"primitive.sh"),str(self.job),mode],
            cwd=ROOT,env=os.environ.copy(),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,text=True,bufsize=1)
        self.reader=Thread(target=self.read,daemon=True)
        self.reader.start()

    def read(self):
        try:
            with (self.job/"process.log").open("a",buffering=1) as log:
                for line in self.process.stdout:
                    log.write(line)
                    if "RUA_RESPONSE " in line:
                        message,_=json.JSONDecoder().raw_decode(line.split("RUA_RESPONSE ",1)[1])
                        self.queue.put(("response",message))
                    elif "RUA_READY" in line:
                        self.queue.put(("ready",None))
                    elif "RUA_CLOSED" in line:
                        self.queue.put(("closed",None))
                    else:
                        # Before RUA_READY there is no request ID or RUA_RESPONSE.
                        # Keep the exception, not source lines or wrapper boilerplate.
                        if line.startswith("RUA_ERROR "):
                            self.failure = line.removeprefix("RUA_ERROR ").strip()
                        elif re.match(r"^[\w.]+(?:Error|Exception): ", line):
                            self.failure = line.strip()
                        emit(event="progress",text=line.rstrip())
        except Exception as error:
            (self.job/"stop.request").touch()
            self.queue.put(("error",str(error)))
        finally:
            self.queue.put(("exit",None))

    def exit_message(self):
        failure = self.failure
        phase = "C6 控制进程退出" if self.ready else "C6 控制进程启动失败"
        if failure == "RuntimeError: cr_create_robot returned 3":
            failure = "连接右臂控制柜 192.0.2.6 超时（cr_create_robot 返回 3）"
        if not failure:
            code = self.process.poll()
            failure = f"退出码 {code}" if code is not None else "控制进程输出已关闭"
        return f"{phase}，{failure}\n日志 {self.job/'process.log'}"

    def receive(self,wanted):
        while True:
            if stop.is_set():
                (self.job/"stop.request").touch()
            try:
                kind,value=self.queue.get(timeout=.1)
            except Empty:
                # The process can exit before the reader queues its final lines.
                if self.process.poll() is not None and self.queue.empty():
                    raise RuntimeError(self.exit_message())
                continue
            if kind=="error":
                raise RuntimeError("控制进程输出异常: "+value)
            if kind=="exit":
                if stop.is_set():raise InterruptedError("task stopped")
                raise RuntimeError(self.exit_message())
            if kind==wanted:return value
            if kind=="closed":raise InterruptedError("control session closed")

    def call(self,request,mode):
        if not self.ready:
            self.receive("ready")
            self.ready=True
        if stop.is_set():raise InterruptedError("task stopped")
        number=self.next_id
        self.next_id+=1
        self.process.stdin.write(json.dumps({"id":number,"mode":mode,"request":request},allow_nan=False)+"\n")
        self.process.stdin.flush()
        reply=self.receive("response")
        if reply.get("id")!=number:raise RuntimeError("控制工具应答编号不匹配")
        if "fatal" in reply:
            raise RuntimeError(reply["fatal"])
        return reply["result"]

    def close(self):
        if self.process.poll() is None:
            (self.job/"stop.request").touch()
            try:
                self.process.stdin.write('{"close":true}\n')
                self.process.stdin.flush()
            except (BrokenPipeError,OSError):
                pass
        if self.process.stdin is not None:
            try:self.process.stdin.close()
            except (BrokenPipeError,OSError):pass
        # The subprocess owns stop and halt verification. Do not terminate
        # it while it may still be completing those operations.
        self.process.wait()
        self.reader.join(timeout=2)


primitive_session=None


def call_primitive(request,mode):
    if primitive_session is not None:
        return primitive_session.call(request,mode)
    job=Path(tempfile.mkdtemp(prefix="rua-primitive.",dir=WORK))
    real_task.active_job=job
    (job/"request.json").write_text(json.dumps(request,allow_nan=False))
    run_child(["bash",str(BASE/"primitive.sh"),str(job),mode],os.environ.copy(),motion=mode=="move")
    return json.loads((job/mode/"result.json").read_text())


RECORD_FPS = 6.


def camera_pairs():
    while not stop.wait(.05):
        with lock:
            pair = (frames.get("beam"), frames.get("wrist"))
        if all(pair):
            yield pair


def timed_pairs(pairs):
    """Put complete, newly received pairs on the recording's fixed timebase."""
    start = previous = None
    index = 0
    for pair in pairs:
        times = tuple(frame["time"] for frame in pair)
        if previous is not None and any(t <= p["time"] for t, p in zip(times, previous)):
            continue
        if start is None:
            start = max(times)
        slot = round((max(times) - start) * RECORD_FPS)
        if slot < index:
            continue
        # If acquisition missed a slot, hold the whole pair and label it as such.
        while index < slot:
            yield index, previous, True
            index += 1
        yield index, pair, False
        previous = pair
        index += 1


def record_views(job):
    """Record synchronized local RGB views for diagnosis alongside the primitive log."""
    writer = None
    try:
        with (job / "camera-times.jsonl").open("w", buffering=1) as timeline:
            for index, pair, repeated in timed_pairs(camera_pairs()):
                if not repeated:
                    view = cv2.cvtColor(np.concatenate([f["rgb"] for f in pair],axis=1),cv2.COLOR_RGB2BGR)
                if writer is None:
                    height, width = view.shape[:2]
                    writer = cv2.VideoWriter(str(job / "dual-rgb.mp4"),
                                             cv2.VideoWriter_fourcc(*"mp4v"), RECORD_FPS, (width, height))
                    if not writer.isOpened():
                        raise RuntimeError("local dual-camera recorder unavailable")
                writer.write(view)
                timeline.write(json.dumps({"frame": index, "video_s": index / RECORD_FPS,
                                           "beam_time": pair[0]["time"], "wrist_time": pair[1]["time"],
                                           "repeated": repeated}) + "\n")
    except Exception as error:
        emit(event="progress", text=f"Local camera recording: {error}")
    finally:
        if writer is not None:
            writer.release()


def contact_note(contact):
    status = contact["status"]
    detail = {"target_reached": "travel limit only, no threshold crossing",
              "short_of_target": "stopped short, no threshold crossing",
              "contact_detected": "force change, check for side contact",
              "feedback_unavailable": "measurement failed"}.get(status, "")
    values = [f"{status} ({detail})"]
    for key, name in (("peak_force_change_norm", "peak"), ("threshold", "threshold"),
                      ("settled_force_change_norm", "after halt"),
                      ("settled_torque_change_norm", "torque change after halt")):
        if key in contact:
            values.append(f"{name} {contact[key]:.3f}")
    if "settled" in contact and not contact["settled"]["available"]:
        values.append("no settled reading")
    if "seat_z" in contact:
        values.append(f"{contact['above_seat_mm']:+.1f} mm above estimated seat")
    return ", ".join(values) + ". Move.ok describes pose only. Verify support before opening."


class C6Host(ArmHost):
    public=(*ArmHost.public, "lower_to_support")
    cams=CAMERAS
    aliases={"beam":"over_shoulder","head":"over_shoulder"}
    finger_stroke_m=.145

    def __init__(self,instruction,sam,attach,*,read_only=False,initial=None):
        self.instruction=instruction
        self.read_only=read_only
        self.live=initial if initial is not None else call_primitive({"action":"state"},"state")["state"]
        self.home_state=deepcopy(self.live)
        self.release_z=None
        self.pick_at=self.pick_angles=None
        self.held_force_reference=None
        self.previous_force=None
        self.last_contact=None
        self.clock=0
        self.failed=False
        self.attachments=[]
        self.frame_after=0.
        self.att=attach
        session=SimpleNamespace(over=False,step=0,step_limit=None)
        tcp=np.eye(4)
        tcp[:3,:3]=rotation_of(*self.live["angles"])
        tcp[:3,3]=self.live["at"]
        super().__init__(session,{"start":{"tcp":tcp}},attach=attach)
        self.scene=C6DepthScene("",cams=list(self.cams),client=sam,check_cam=self.check_cam)
        self.scene.bind(self.views,hand=self._hand_pose)

    def _tcp(self):
        return np.array(self.live["at"])

    def _hand_pose(self):
        pose = np.eye(4)
        pose[:3, :3] = rotation_of(*self.live["angles"])
        pose[:3, 3] = self._tcp()
        return pose

    def prepare_gripper(self):
        """Open an empty jaw once at task start, before the first observation."""
        if self.read_only or self.live["holding"] is not False:
            return
        if self.live.get("fully_open", self.live["width_m"] >= self.finger_stroke_m):
            return
        emit(event="phase", text="初始空爪未全开，原地张开夹爪")
        grip = self._gripper("open")
        # Opening changes the fingertip centre even when the joints stay put.
        self.home_state = deepcopy(self.live)
        self.start_tcp = self._hand_pose()
        emit(event="phase", text=f"夹爪开度回读 {grip.width_m*1000:.1f} mm")
        return grip

    def views(self,cams=None):
        seen=snapshot(self.frame_after)
        times=(seen["beam"]["time"],seen["wrist"]["time"])
        if self._views is None or self._views[0]!=times:
            self._views=(times,{name:camera_view(name,seen["beam" if name=="over_shoulder" else "wrist"],self.live,self.clock) for name in self.cams})
        return self._views[1]

    def _advance(self, steps):
        self.clock += steps
        self.frame_after = time.monotonic()
        self._views = None
        # A look earlier in this cell belongs to the old pose, including its overlays.
        self.attachments.clear()

    def _task(self):
        return R.TaskInfo(self.instruction,self.clock,None,tuple(self.home_state["at"]),tuple(self.home_state["angles"]))

    def _state(self):
        s=self.live
        state = R.Status(None,None,tuple(s["at"]),tuple(s["angles"]),s["width_m"]/.145,s["width_m"],
                        s.get("goal_width_m",s["width_m"])/.145,s["holding"],float(np.linalg.norm(self._tcp()-self.home_state["at"])*1000),
                        turn_deg(rotation_of(*s["angles"]),rotation_of(*self.home_state["angles"])))
        state.pick_at, state.pick_angles = self.pick_at, self.pick_angles
        return state

    def placement_hint(self):
        if not self.live["holding"]:
            return ""
        lines = []
        if self.pick_at is not None:
            lines.append(f"Post-close fingertips z={self.pick_at[2]:.5f} m, angles={self.pick_angles}. "
                         "For a level block use robot.lower_to_support(source_z, support_z) for final seating.")
        if self.last_contact:
            lines.append(contact_note(self.last_contact))
        else:
            lines.append("No contact observation for the last move.")
        return " ".join(lines)

    def force_observation(self):
        force = dict(self.live["force"])
        if not force.get("available"):
            return force
        current = {"at": list(self.live["at"]), "angles": list(self.live["angles"]),
                   "raw": list(force["raw"])}
        if self.live["holding"]:
            if self.held_force_reference is None:
                self.held_force_reference = current
            reference = self.held_force_reference
            delta = np.subtract(current["raw"], reference["raw"])
            force["first_held_at"] = reference["at"]
            force["first_held_angles"] = reference["angles"]
            force["raw_delta_from_first_held"] = delta.round(4).tolist()
            force["force_change_norm"] = round(float(np.linalg.norm(delta[:3])), 4)
            force["torque_change_norm"] = round(float(np.linalg.norm(delta[3:])), 4)
            if self.previous_force:
                force["raw_delta_from_previous"] = np.subtract(current["raw"], self.previous_force["raw"]).round(4).tolist()
            self.previous_force = current
        else:
            self.held_force_reference = self.previous_force = None
        return force

    def dispatch(self,name,args,kwargs):
        if stop.is_set() or self.failed:
            raise Stop("the real task is stopped")
        try:
            if name == "state" and not args and not kwargs:
                self.live = call_primitive({"action": "state", "force": True}, "state")["state"]
                if not self.live["holding"]:
                    self.pick_at=self.pick_angles=None
                status = self._state()
                status.force = self.force_observation()
                return status
            return super().dispatch(name,args,kwargs)
        except (InterruptedError,Stop) as error:
            raise Stop(str(error) or "the real task is stopped") from error
        except RuntimeError as error:
            # An actual device/stream failure ends the episode; the model
            # cannot start another primitive until the operator restarts.
            self.failed=True
            raise Stop(str(error)) from error
        except (ValueError,KeyError) as error:
            raise CallFailed("ValueError",str(error)) from error

    def _preview(self, request):
        """A rejected candidate is a dry-run result, so a search can continue."""
        if stop.is_set():raise Stop("operator stopped")
        emit(event="phase",text=f"仅预演 · {json.dumps(request,ensure_ascii=False)}")
        try:
            result = call_primitive(request,"preview")
        except RuntimeError as exc:
            raise Refused(str(exc)) from exc
        s = self._state()
        why = result.get("error") or ""
        move = R.Move(not why, False, tuple(request["xyz"]), tuple(request["angles"]),
                      s.at, s.angles, dry_run=True, why=why)
        move.contact = None
        return move

    def _execute(self,request):
        if self.read_only:
            raise Refused("This session is read-only")
        if stop.is_set():raise Stop("operator stopped")
        emit(event="phase",text=f"robot.{request['action']} {json.dumps(request,ensure_ascii=False)}")
        result=call_primitive(request,"move")
        if result.get("error"):
            raise Refused("Plan not executed: "+result["error"])
        self.last_contact=result.get("contact")
        self.live=result["state"]
        self._advance(result["steps"])
        return result["steps"]

    def _goto(self,xyz=None,*,by=None,pitch=None,yaw=None,roll=None,grip=None,speed=None,dry_run=False,force_delta=None):
        if xyz is not None and by is not None:raise Refused("use xyz or by, not both")
        if grip is not None:
            raise Refused("C6: call robot.gripper separately at a stationary pose, then robot.goto")
        start=self._tcp()
        if isinstance(xyz, RR.Thing):
            xyz = self.scene.current(xyz)
        target=point_of(xyz) if xyz is not None else start+point_of(by) if by is not None else start
        angles=[float(x if x is not None else y) for x,y in zip((pitch,yaw,roll),self.live["angles"])]
        request={"action":"goto","xyz":target.tolist(),"angles":angles,"speed":speed}
        if force_delta is not None:
            threshold = float(force_delta)
            if not np.isfinite(threshold) or threshold <= 0:
                raise Refused("force_delta must be positive")
            request["force_delta"] = threshold
            if speed is None:
                request["speed"] = .01
        if dry_run:
            return self._preview(request)
        steps=self._execute(request)
        s=self._state()
        error=float(np.linalg.norm(np.subtract(s.at,target))*1000)
        rotation_error=turn_deg(rotation_of(*s.angles),rotation_of(*angles))
        contact = self.last_contact if force_delta is not None else None
        notes = []
        moved = steps > 0
        reached = error <= 10 and rotation_error <= 5
        why = ""
        if contact:
            moved = contact.get("arm_steps", max(0, steps - 1)) > 0
            if contact["status"] == "feedback_unavailable":
                reached = False
                why = contact.get("sample", {}).get("reason") or "force feedback unavailable"
            elif contact["status"] == "target_reached" and not reached:
                contact["status"] = "short_of_target"
            if not moved:
                reached = False
                why = why or "approach ended before the first motion point"
            notes.append(contact_note(contact))
        result = R.Move(reached,moved,tuple(target),tuple(angles),s.at,s.angles,
                        err_mm=error,err_deg=rotation_error,steps=steps,
                        notes=notes,why=why)
        result.contact = contact
        return result

    def _lower_to_support(self, source_z, support_z, *, force_delta=2.5, dry_run=False):
        """One vertical contact move. Only a level, unchanged grasp has a known bottom offset."""
        if not self.live["holding"] or self.pick_at is None:
            raise Refused("No post-close pickup reference for this grasp")
        if not np.allclose(rotation_of(*self.pick_angles)[2], self._hand_pose()[2, :3]):
            raise Refused("Grasp tilt changed. Re-estimate the lowest corner and use goto with force_delta.")
        source, support = float(source_z), float(support_z)
        seat = self.pick_at[2] + (support - source)
        x, y, z = self.live["at"]
        if not np.isfinite(seat) or seat >= z or force_delta is None:
            raise Refused("Need a lower estimated seating height in metres and a positive force_delta")
        move = self._goto((x, y, seat), force_delta=force_delta, dry_run=dry_run)
        if move.contact:
            move.contact.update(seat_z=seat, above_seat_mm=(move.at[2] - seat) * 1000)
            move.notes[-1] = contact_note(move.contact)
        return move

    def _arc(self,center,angle,*,axis=(0,0,1),grip=None,speed=None,dry_run=False):
        if grip is not None:raise Refused("call robot.gripper separately on C6")
        if isinstance(center, RR.Thing):
            center = self.scene.current(center)
        c=point_of(center);a=np.array({"x":[1,0,0],"y":[0,1,0],"z":[0,0,1]}.get(axis,axis) if isinstance(axis,str) else axis,float)
        if a.shape!=(3,) or not np.linalg.norm(a):raise Refused("axis must be a direction")
        a/=np.linalg.norm(a);turn=Rotation.from_rotvec(a*np.radians(float(angle)))
        target=c+turn.apply(self._tcp()-c)
        angles=angles_of(turn.as_matrix()@rotation_of(*self.live["angles"]))
        request={"action":"goto","xyz":target.tolist(),"angles":list(angles),"speed":speed,
                 "arc":{"center":c.tolist(),"axis":a.tolist(),"angle":float(angle)}}
        if dry_run:
            return self._preview(request)
        steps=self._execute(request)
        s=self._state()
        error=float(np.linalg.norm(np.subtract(s.at,target))*1000)
        rotation_error=turn_deg(rotation_of(*s.angles),rotation_of(*angles))
        return R.Move(error<=10 and rotation_error<=5,True,tuple(target),tuple(angles),s.at,s.angles,
                      err_mm=error,err_deg=rotation_error,steps=steps)

    def _gripper(self,opening):
        if isinstance(opening,str):
            if opening not in ("open","close","closed"):raise Refused("use 'open', 'close' or 0..1")
            fraction=1. if opening=="open" else 0.
        else:fraction=float(opening)
        if not 0<=fraction<=1:raise Refused("opening is a fraction between 0 and 1")
        was_holding = self.live["holding"]
        before = self._hand_pose()
        steps=self._execute({"action":"gripper","width_mm":max(.05,145*fraction)})
        s=self._state()
        grip = R.Grip(s.gripper,s.width_m,s.holding,fraction,steps,None)
        if s.holding != was_holding:
            self.held_force_reference=self.previous_force=None
        if s.holding and not was_holding:
            self.release_z = None
            self.pick_at, self.pick_angles = s.at, s.angles
            shift = ((np.asarray(s.at) - before[:3,3]) * 1000).round(1).tolist()
            grip.notes.append(f"Post-close fingertip z={s.at[2]:.5f} m, fingertip shift {shift} mm XYZ.")
            self.scene.grasped(self._hand_pose())
        elif was_holding and not s.holding:
            # Report subsequent retreat relative to the open fingers, excluding
            # the change in fingertip length during the gripper stroke itself.
            self.release_z = s.at[2]
            self.pick_at=self.pick_angles=None
            self.scene.released(before)
        grip.pick_at, grip.pick_angles = self.pick_at, self.pick_angles
        return grip

    def _home(self):
        s=self.home_state
        before=self.clock
        self._goto(s["at"],pitch=s["angles"][0],yaw=s["angles"][1],roll=s["angles"][2])
        state=self._state()
        return R.Homing(state.home_mm,state.home_deg,self.clock-before)

    def _wait(self,n):
        if isinstance(n,bool) or int(n)!=n or not 1<=n<=400:raise Refused("wait needs 1..400 whole steps")
        if stop.wait(float(n)*.05):raise Stop("operator stopped")
        self._advance(int(n))
        return R.Waited(int(n),.05,None)


SYSTEM="""You are Fast-RUA on the right C6 robot. Follow the user's task. The calibrated workcell has an external
over_shoulder RGB-D camera and a wrist RGB-D camera. World coordinates in metres, tabletop z=0.800,
+Z up, external image left is +X. The controlled point is the centre of the metal fingertips at their
current opening. Tool orientation uses Fast-RUA pitch/yaw/roll in degrees; pitch 90 points down and
yaw 0 closes along world Y. Parallel gripper maximum opening 0.145 m; numeric openings are fractions
of this stroke. Do not assume any particular object or destination. Use the official Python tool
in the persistent sandbox: robot.find(camera, short English phrase), robot.measure(target), robot.look(),
robot.to_world(camera, pixel), robot.to_pixel(xyz, camera), robot.state().
For a unique object, robot.measure("blue cube") already finds and measures it in both views.
Save results by assignment, e.g. gray = robot.measure("gray box"). Printing a measurement
does not create a variable. Recheck the opening after removing an object from it and
resolve any change of center above the opening before descending.
Use find first when selecting a particular outline. Group consecutive actions in one Python
call when their conditions can be checked in code. Return for visual decisions after look.
You can try several dry_run poses in one loop, checking each Move.ok and Move.why.
Read fresh stationary six-axis cabinet force/torque with robot.state().force (a dictionary with
available, raw, control, raw_span, control_span, samples and mode when available). Compare
loaded airborne and near-support readings at the same wrist orientation. A first held sample reference,
force_change_norm, torque_change_norm and raw channel changes are provided on subsequent held
readings; the first held sample is only an airborne baseline if actually taken in free space.
Use the placement skill. When stacking, measure the lower block top, and reassess any clear
contact at that height before further descent.
robot.goto(xyz or by=..., pitch=..., yaw=..., roll=..., speed=..., dry_run=...) and robot.arc(...) plan (speed is in m/s, 0.01 to 0.30, default 0.08)
and execute motions; robot.gripper('open'/'close' or fraction) changes grip at a stationary pose.
To set a level rigid block down on a table, tray floor or another block, use
m = robot.lower_to_support(source_z, support_z) for the short final descent. It uses the
actual post-close fingertips, holds XY and grip, samples force each cycle and reports
the change after halt. Print m and inspect robot.look("all") before deciding to open
in a later turn. Move.ok and target_reached give no evidence of support by themselves.
For other geometry use robot.goto(xyz, speed=0.01, force_delta=2.5) with a measured travel limit.
For rigid blocks intended to stay level, first choose a wrist orientation reachable at both
pickup and destination. Hold that orientation through transport and placement. If 90 degrees
is singular at the tray, use a suitable inclined grasp from the original pickup. Inspect
the held object immediately after a short lift, using robot.look("all") and ending the Python
cell to inspect both images before transport. If the cube is appreciably tilted, select a clear
tabletop patch, lower close to it, open to let the block settle, remeasure and regrasp.
Use the grasp skill to choose the new grasp and inspect again before carrying the cube.
On C6 use separate gripper and goto calls rather than the combined grip= argument. Results are actual
encoder feedback; a dry run changes no state. Use SAM3 masks and measurements before choosing grasp
and release locations. For a rotated cube, use the measured face-aligned grip_yaw or its
90-degree alternative, keeping roll zero for an inclined wrist. Do not default yaw to zero
unless aligned with the cube faces. A goto interpolates translation and rotation together.
For a tabletop cube, complete XY and wrist alignment above the surrounding blocks, including
any correction after remeasurement. Descend with a separate robot.goto(by=(0,0,dz)) at fixed
orientation and lift vertically after closing. Account for both open fingers near neighbors.
Depth measures visible surfaces and may be uncertain. Inspect results after
grasp and placement. Before starting the next block in a stack, visually verify the lower block
is fully inside the tray and stable. If its placement is wrong, remeasure and correct it before
proceeding with the next block. An observation alone does not correct the placement. Avoid pressing the desk or objects with the arm. Use short Python calls with
print() and verify observations; you may keep variables between turns. When done or unable to proceed,
use finish with status done or stuck and a summary. Once all requested objects are visually verified
in their intended arrangement, finish immediately. The latest measured coordinates supersede their
original pickup coordinates. Never revisit an old pickup merely because it appears in earlier code;
if correction is needed, identify the actual misplaced object and use its current measured pose.
No Python filesystem, network or direct hardware
access is needed. Only robot tools provide robot I/O."""


def system_with_grasp_skill():
    return SYSTEM + "\n\n" + (BASE/"skills/grasping.md").read_text(encoding="utf-8")


def image_part(name,image):
    buffer=BytesIO();Image.fromarray(image).save(buffer,format="JPEG",quality=90)
    return [{"type":"text","text":name},{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+base64.b64encode(buffer.getvalue()).decode()}}]


def compact_conversation(messages, recent=5):
    """Keep complete recent tool turns and the original task card.

    The Python sandbox keeps variables, so older raw tool dumps need not be
    carried indefinitely in the 24K-token inference context.
    """
    starts=[i for i,m in enumerate(messages) if m["role"]=="assistant"]
    if len(starts)<=recent:
        return messages
    cut=starts[-recent]
    older=messages[2:cut]
    notes=[]
    for msg in older:
        if msg["role"]=="tool":
            notes.append(str(msg.get("content",""))[:360])
    task=deepcopy(messages[1])
    content=task["content"]
    if not isinstance(content,list):
        content=[{"type":"text","text":str(content)}]
    # Replace any previous compacted note, keeping one rather than growing it.
    content=[part for part in content if not (part.get("type")=="text" and part.get("text","").startswith("Earlier tool results:"))]
    if notes:
        content.append({"type":"text","text":"Earlier tool results (Python variables still exist):\n"+"\n".join(notes[-6:])})
    task["content"]=content
    return [messages[0],task,*messages[cut:]]


def decode_tool_turn(reply):
    """Check the entire reply before executing any part of it."""
    if getattr(reply, "finish_reason", None) == "length":
        raise ValueError("模型输出达到长度上限")
    decoded = []
    for call in reply.calls:
        try:
            call_id = call["id"]
            fn = call["function"]
            name = fn["name"]
            args = json.loads(fn["arguments"])
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("工具调用格式不完整") from exc
        if not isinstance(args, dict) or name not in ("python", "finish"):
            raise ValueError("工具名称或参数无效")
        if name == "python" and not (isinstance(args.get("code"), str) and args["code"].strip()):
            raise ValueError("Python 工具缺少代码")
        if name == "finish" and not args.get("status"):
            raise ValueError("结束工具缺少任务状态")
        decoded.append((call_id, name, args))
    return decoded


def conversation(prompt,host,kernel,client):
    # Keep model reasoning observable through its returned calls and results,
    # aligned with the local video and device timeline.
    def record_event(kind, **data):
        if primitive_session is not None:
            with (primitive_session.job / "agent-events.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"time": time.monotonic(), "event": kind, **data},
                                     ensure_ascii=False) + "\n")

    record_event("task", prompt=prompt)
    release_skill = (BASE/"skills/after_release.md").read_text(encoding="utf-8").strip()
    initial_grip = host.prepare_gripper()
    if initial_grip is not None:
        record_event("initial_open", width_m=initial_grip.width_m, steps=initial_grip.steps)
    tools=deepcopy(TOOLS)
    finish=tools[-1]["function"]
    finish["description"]="End this real-robot session when the user task is achieved or you cannot proceed. There is no automatic task success signal. Summarize the result for the user."
    finish["parameters"]["properties"]["status"]["enum"].append("done")
    finish["parameters"]["properties"]["status"]["description"]="done: the user task is complete; stuck or keep_partial: explain what remains"
    pictures=host.pictures()
    content=[{"type":"text","text":f"Task: {prompt}\n{host._state()}"}]
    for name,img in pictures.items():content.extend(image_part(name,img))
    messages=[{"role":"system","content":system_with_grasp_skill()},{"role":"user","content":content}]
    emit(event="phase",text="C6 抓取技能已加载")
    repair = None
    while not stop.is_set() and not host.failed:
        query = messages
        if repair:
            # Keep the last observation and successful history. Never put a
            # partial assistant call or the temporary repair hint in history.
            query = [*messages[:-1], dict(messages[-1], content=[*messages[-1]["content"], repair])]
        try:
            reply=client.ask(query,tools,deadline=time.monotonic()+75,stop=stop.is_set)
        except GatewayError as error:
            if error.kind == "stopped":
                raise Stop("已取消推理请求") from error
            record_event("inference_error", kind_code=error.kind, status=error.status, reason=str(error))
            if error.status == 0:
                emit(event="error", text="推理服务未返回有效响应，重试后仍失败。本轮没有下发新动作，任务已结束。")
                return
            raise
        record_event("decision", message=reply.raw_message, seconds=round(reply.seconds, 2),
                     attempts=getattr(reply, "attempts", 1), finish_reason=getattr(reply,"finish_reason",None),
                     output_tokens=getattr(reply,"usage",{}).get("completion"))
        try:
            calls = decode_tool_turn(reply)
        except ValueError as error:
            record_event("invalid_reply", reason=str(error), retry=repair is None)
            if repair:
                emit(event="error",text=f"{error}，重新生成后仍不完整。未执行本轮动作。")
                return
            emit(event="phase",text=f"{error}，正在重新生成本轮指令")
            repair = {"type":"text","text":(
                "Your last response was incomplete. None of its calls ran. Continue from the last "
                "confirmed result without repeating earlier successful actions. Return one short, "
                "complete tool call: python with a nonempty code string for the next step, "
                "or finish with status and summary if done or stuck.")}
            continue
        repair = None
        emit(event="decision",text=json.dumps(reply.raw_message,ensure_ascii=False),seconds=round(reply.seconds,2))
        if not calls:
            emit(event="done",text=reply.text or "模型没有返回工具调用");return
        # Preserve the persistent Python conversation, but keep only the most
        # recent camera images in the 8-image server window.
        msg={"role":"assistant","content":reply.text or None,"tool_calls":reply.calls}
        messages.append(msg)
        host.attachments.clear()
        for call_id, name, args in calls:
            if name=="finish":
                emit(event="done",text=args.get("summary","任务结束"));return
            # Variables, devices and images can change without a robot clock tick.
            result=kernel.run(args["code"])
            text=result.output+("\n"+result.error if result.error else "")
            if result.stopped or host.failed or stop.is_set():
                reason=next((c["stop"] for c in reversed(result.calls) if c.get("stop")),None)
                reason=reason or result.error or ("收到停止请求" if stop.is_set() else "执行会话已结束")
                record_event("stopped",call_id=call_id,text=text,reason=reason)
                emit(event="error" if host.failed else "done",text=f"任务已停止，{reason}")
                return
            record_event("tool_result", call_id=call_id, text=text)
            emit(event="tool_result",text=text)
            messages.append({"role":"tool","tool_call_id":call_id,"content":text[:4500] or "(no output)"})
        for m in messages:
            if isinstance(m.get("content"),list):
                m["content"]=[p for p in m["content"] if p.get("type")!="image_url" and p.get("text")!=release_skill]
        fresh=[{"type":"text","text":"Review the tool result. If the user's task is complete, call finish; otherwise choose the next tool call."}]
        attached=host.attachments or [(name,v.image) for name,v in host.views().items()]
        for name,image in attached[-8:]:fresh.extend(image_part(name,image))
        fresh.insert(1,{"type":"text","text":f"Current robot state: {host._state()}"})
        if hint := host.placement_hint():
            fresh.insert(2,{"type":"text","text":hint})
        evidence = host.scene.current_measurements()
        goal = f"User goal: {prompt}"
        if evidence:
            goal += f"\nLatest object evidence (use these positions rather than old pickup coordinates):\n{evidence}"
        if host.release_z is not None and not host.live["holding"]:
            dz = (host.live["at"][2] - host.release_z) * 1000
            fresh.append({"type":"text","text":release_skill})
            fresh.append({"type":"text","text":f"\nGripper holding changed from True to False. Fingertip Z change since opening: {dz:+.0f} mm.\n{goal}"})
        elif evidence:
            fresh.insert(2,{"type":"text","text":goal+"\nIf this arrangement satisfies the goal, call finish. If not, identify and remeasure the object requiring correction."})
        messages.append({"role":"user","content":fresh})
        messages=compact_conversation(messages)
    emit(event="done",text="任务结束")


def main(prompt):
    global primitive_session
    threads=[Thread(target=camera,args=("beam","BEAM_CAMERA_SERIAL",True),daemon=True),
             Thread(target=camera,args=("wrist","WRIST_CAMERA_SERIAL",True),daemon=True)]
    for t in threads:t.start()
    sam=client=kernel=recorder=None
    try:
        emit(event="phase",text="连接 C6 并加载本机 SAM3")
        primitive_session=PrimitiveClient()
        recorder=Thread(target=record_views,args=(primitive_session.job,),daemon=True)
        recorder.start()
        sam=LocalSAM()
        photos=[]
        host=C6Host(prompt,sam,lambda kind,image,caption:photos.append((caption,image)))
        host.attachments=photos
        workspace=Path(tempfile.mkdtemp(prefix="rua-general.",dir=WORK))/"sandbox"
        kernel=Kernel(workspace,host.dispatch,proxy="rua_harness.real.franka.c6_proxy")
        kernel.start()
        # The upstream sandbox must actually be active before passing cells
        # generated by an untrusted model to the live robot host.
        emit(event="progress",text=kernel.sandbox_note)
        if "landlock ABI" not in kernel.sandbox_note or "no network, programs, processes or signals" not in kernel.sandbox_note or "failed" in kernel.sandbox_note:
            raise RuntimeError("官方 Python 沙箱不可用")
        client=DFlashClient(int(os.environ.get("RUA_PORT","18727")),model=os.environ.get("RUA_MODEL","fast-rua-qwen27b-dflash"))
        conversation(prompt,host,kernel,client)
    except (InterruptedError,Stop) as error:
        emit(event="done",text=f"已停止，{error}" if str(error) else "已停止")
    except Exception as error:
        emit(event="error",text=str(error))
        raise
    finally:
        stop.set()
        if primitive_session:
            primitive_session.close()
            primitive_session=None
        if kernel:kernel.close()
        if client:client.close()
        if sam:sam.close()
        for thread in threads:thread.join(timeout=3)
        if recorder:recorder.join(timeout=3)


if __name__=="__main__":
    signal.signal(signal.SIGTERM,lambda *_: stop.set())
    signal.signal(signal.SIGINT,lambda *_: stop.set())
    prompt=sys.stdin.readline().strip()
    Thread(target=lambda:(sys.stdin.read(),stop.set()),daemon=True).start()
    main(prompt)
