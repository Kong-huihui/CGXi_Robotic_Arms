"""Official Fast-RUA Python tools on the C6 controller, with local SAM3."""
from copy import copy, deepcopy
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
from block_depth import is_block, measured_sources, project_top, top_outline, top_surface, tray_floor
from block_rgb import color_reference, fit_cube, held_mask
from cube_tracker import CubeTracker, cube_color, SIDE as CUBE_SIDE, TOP as CUBE_TOP
from g6_clearance import JAW_RADIUS, OPEN_ANGLE, jaw_angle
from placement_motion import MAX_SEARCH
from real_scene import NORMAL, PLANE_MM, REFERENCE_PIXEL, REFERENCE_XY, TABLE_Z, rays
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
from rua_harness.vision.rgbd import DepthScene, DepthView, FLUSH_M, HIGH_Q, SAME_M, TEXT_MIN_SCORE, _Candidate, _Record
from rua_harness.vision.matching import MIN_PIXELS, SAME_IOU, iou, parts
from harness_sim import DFlashClient

import real_task
import base64
from io import BytesIO
from PIL import Image

CAMERAS=("over_shoulder","wrist")
CONTAINER = re.compile(r"\b(box|tray|bin)\b|盒", re.I)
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
    translation=np.r_[REFERENCE_XY,1000*TABLE_Z+80.]-rotation@anchor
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
    if not len(points):
        return None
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
        self.block_templates = {}
        self.lift_fit = None
        self._mask_owner = {}
        self._observing = None
        self._proposals = None
        self.tracker = None
        self.grip_held = False
        self.table_ids = {}
        self.released_colors = set()

    def views(self, cams):
        # Use one RGB-D pair throughout a multi-camera measurement.
        return self._observing if self._observing is not None else super().views(cams)

    def segment(self, view, **prompt):
        segments = super().segment(view, **prompt)
        if self.tracker is None or not CONTAINER.search(prompt.get("text") or ""):
            return segments
        # The best text match can be a similar bin on the floor behind the
        # workstation. Screen the candidates before ranking or assigning IDs.
        # Keep RGB outlines when there is too little depth to decide.
        def plausible(seg):
            if seg.score < TEXT_MIN_SCORE:
                return False
            points = view.points(parts(seg.mask))
            return (len(points) < MIN_PIXELS or
                    np.percentile(points[:, 2], HIGH_Q) >= TABLE_Z - FLUSH_M)
        return [seg for seg in segments if plausible(seg)]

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

    def _tracked_cube(self, target, allowed):
        # Only free tabletop cubes use the calibrated 80 mm prior. Keep the
        # existing held, tray, stack and arbitrary-object measurements intact.
        tracker = self.tracker
        if tracker is None or self.grip_held or self.carried or "over_shoulder" not in allowed:
            return None
        label = target if isinstance(target, str) else getattr(target, "label", "")
        color = cube_color(label)
        if not color or color in self.released_colors:
            return None
        views = self._observing
        wrist = views.get("wrist") if "wrist" in allowed else None
        try:
            obs = tracker.update(views["over_shoulder"], wrist).get(color)
        except (ValueError, cv2.error, np.linalg.LinAlgError) as exc:
            emit(event="progress", text=f"当前帧无法拟合方块，使用原视觉流程。{exc}")
            return None
        if obs is None:
            return None
        if isinstance(target, RR.Mask):
            if (target.cam not in obs.masks or target.frame_id != views[target.cam].frame_id
                    or target.seq != views[target.cam].step
                    or iou(target.pixels, obs.masks[target.cam]) < SAME_IOU):
                return None
        key = self.table_ids.get(color)
        if isinstance(target, RR.Thing) and target.id in self.records:
            key = target.id
        if key is None:
            key = self.next_thing
            self.next_thing += 1
        self.table_ids[color] = key
        score = 1 / (1 + obs.error / 100)
        masks = RR.Views({name: self.register(views[name], mask, label, score, {"text": label})
                          for name, mask in obs.masks.items()})
        points = np.concatenate([views[name].points(mask) for name, mask in obs.masks.items()])
        xy = tuple(round(float(x), 4) for x in obs.xy)
        step = views["over_shoulder"].step
        source = "two-view" if len(masks) == 2 else ("wrist" if "wrist" in masks else "beam")
        source += " RGB-D" if obs.depth_views else " RGB"
        thing = RR.Thing(key, label, True, center_xyz=(*xy, TABLE_Z+CUBE_SIDE/2),
                         top=CUBE_TOP, size=(CUBE_SIDE,)*3, on_z=TABLE_Z,
                         grip_yaw=round(obs.yaw, 1), views=list(masks), masks=masks,
                         step=step, seq=step, frame_ids={cam:m.frame_id for cam,m in masks.items()})
        thing.top_xy = xy
        thing.source_z = TABLE_Z
        thing.face_source = source + " tabletop fit"
        thing.face_span = (CUBE_SIDE, CUBE_SIDE)
        thing.top_pixels = {}
        for name in masks:
            pixel = views[name].camera.pixel([*xy, CUBE_TOP])
            if pixel is not None:
                thing.top_pixels[name] = tuple(map(round, pixel))
        thing.notes.append(f"Tabletop 80 mm cube ({source}, frames={obs.count}), top_xy={xy}, "
                           f"grip_yaw={thing.grip_yaw} deg. Height assumes the bare table. "
                           f"Outline RMS {obs.error:.1f}% of image span.")
        self.records[key] = _Record(thing, points, label)
        self.block_templates.pop(key, None)
        if len(masks) == 2:
            colors = [color_reference(views[name], obs.masks[name]) for name in CAMERAS]
            if all(c is not None for c in colors):
                self.block_templates[key] = (CUBE_SIDE, colors)
        return thing

    def measure(self, target, *, cams="auto"):
        allowed = self._cams(cams)
        self._observing = super().views(self.cams)
        self._proposals = {} if all(c in allowed and c in self._observing for c in CAMERAS) else None
        try:
            thing = self._tracked_cube(target, allowed)
            if thing is None and (isinstance(target, RR.Mask) or (
                    isinstance(target, (list, tuple)) and target and all(isinstance(m, RR.Mask) for m in target))):
                thing = self._measure_masks(target, allowed)
            elif thing is None:
                if isinstance(target, RR.Thing) and target.id in self.records:
                    target = self.records[target.id].thing
                thing = super().measure(target, cams=allowed)
                # A single oblique outline cannot disambiguate scale and range.
                # Recheck a contradictory depth on a newer frame, once, without
                # reusing old pixels or changing the caller's camera selection.
                if getattr(thing, "beam_depth_conflict", False):
                    newer = super().views(self.cams)
                    beam = newer.get("over_shoulder")
                    if beam and beam.frame_id and beam.frame_id != thing.frame_ids.get(beam.cam):
                        self._observing = newer
                        if self._proposals is not None:
                            self._proposals.clear()
                        thing = super().measure(thing, cams=allowed)
                        thing.notes = [n.replace("moved ", "Raw center estimate changed by ", 1)
                                       if n.startswith("moved ") else n for n in thing.notes]
                        thing.notes.append("Rechecked on a newer frame. The first beam depth "
                                           "placed the fitted center below the table.")
        finally:
            self._observing = None
            self._proposals = None
        if thing.found:
            hand = self.hands.get(self.by_hand.get(thing.id))
            if thing.id in self.carried and hand is not None:
                # Also rebase a fresh measurement made from a stale text/point prompt.
                self.carried[thing.id] = np.asarray(hand(), float).copy()
                self.lift_fit = None
            self._mask_owner = {i: owner for i, owner in self._mask_owner.items() if i in self.masks}
            self._mask_owner.update((m.id, thing.id) for m in thing.masks.values())
        self.latest_measurements.pop(thing.label, None)
        key = thing.id if thing.found else thing.label
        previous = self.latest_measurements.pop(key, None)
        if (previous and thing.found and getattr(previous, "top_xy", None)
                and getattr(thing, "top_xy", None) and is_block(thing.label)):
            delta = np.linalg.norm(np.subtract(thing.top_xy, previous.top_xy)) * 1000
            thing.notes = [f"Top-face XY estimate changed by {delta:.1f} mm since last measured."
                           if note.startswith("moved ") else note for note in thing.notes]
        if previous and thing.found and previous.step != thing.step and CONTAINER.search(thing.label):
            dx, dy = np.rint(1000 * np.subtract(thing.center[:2], previous.center[:2]))
            if dx or dy:
                thing.center_update = (f"Center estimate changed by ({dx:+.0f}, {dy:+.0f}) mm in XY. "
                                       "Check both opposing edges. Occlusion alone can shift this estimate.")
                thing.notes.insert(0, thing.center_update)
        self.latest_measurements[key] = thing
        return thing

    def _place(self, key, rec):
        # Side faces bias the full cloud. Track a level block from its fitted
        # face XY and measured centre Z through the harness's grasp transform.
        xy = getattr(rec.thing, "top_xy", None)
        if xy is not None and (key in self.carried or rec.moved is not None):
            block = replace(rec.thing, center_xyz=(*xy, rec.thing.center[2]))
            rec = replace(rec, thing=block)
        return super()._place(key, rec)

    def held_block_xy(self):
        if len(self.carried) != 1:
            return None
        key = next(iter(self.carried))
        rec = self.records.get(key)
        if rec is None or getattr(rec.thing, "top_xy", None) is None:
            return None
        return self._place(key, rec)[:2]

    def held_block_below_fingers(self, hand):
        if self.lift_fit is None:
            return None
        key, cube = self.lift_fit
        if len(self.carried) != 1 or key not in self.carried:
            return None
        return cube.below_fingers(self.carried[key], hand)

    def observe_lift(self, views, hand):
        """Rebase the carried centre from the first visible lift, before tray occlusions."""
        if self.lift_fit is not None or len(self.carried) != 1:
            return
        key = next(iter(self.carried))
        rec = self.records.get(key)
        if key not in self.block_templates or rec is None or getattr(rec.thing, "top_xy", None) is None:
            return
        side, colors = self.block_templates[key]
        center = self._place(key, rec)
        pairs = []
        for name, color in zip(CAMERAS, colors):
            view = views[name]
            mask = held_mask(view, color, center, side)
            if mask is None:
                return
            pairs.append((view, mask))
        cube = fit_cube(pairs, center, side, hand=hand)
        if cube is None:
            return
        # The harness applies hand_now @ inv(hand_at_measurement) @ rec.moved.
        # Rebase once, without overwriting the original measurement or the hand pose.
        rec.moved = np.eye(4)
        rec.moved[:3, 3] = cube.center - [*rec.thing.top_xy, rec.thing.center[2]]
        self.carried[key] = hand.copy()
        self.lift_fit = (key, cube)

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
            thing = super()._from_candidates(cands, label, text=text, masks=masks,
                                              notes=notes, keep_id=keep_id)
            if thing.found and is_block(label):
                self._block_face(thing)
            return thing
        beam, wrist, (estimate, estimates) = pair
        masks = dict(masks)
        for c in (beam, wrist):
            if c.view.cam not in masks:
                masks[c.view.cam] = self.register(c.view, c.pixels, label, c.score, {"text": text})
        raw = estimate["raw_fraction"]
        sources = measured_sources(beam, wrist, estimate)
        # If both detectors saw just one object and depth grouping alone split
        # them, that second observation no longer represents another instance.
        if len(cands) == 1 and all(len(self._proposals.get(c, [])) == 1 for c in CAMERAS):
            notes = [n for n in notes or [] if not n.startswith(f"other '{label}' seen:")]
        thing = super()._from_candidates(sources, label, text=text, masks=masks,
                                        notes=notes, keep_id=keep_id)
        estimate["geometry"] = sources[0].view.cam if len(sources) == 1 else "both"
        thing.wrist_depth = estimate
        thing.wrist_estimates_m = estimates
        self._block_face(thing, pair)
        thing.notes = [n.replace("seen by ", "dimensions measured by ", 1)
                       if n.startswith("seen by ") else n for n in thing.notes]
        gap = estimate["median_gap_mm"]
        thing.notes.insert(0, f"Dimensions from {estimate['geometry']}. Wrist raw {raw:.0%}, "
                           f"{estimate['coverage']:.0%} with level top projection. "
                           "Missing top depths estimated from over_shoulder."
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

    def current_measurements(self, step=None):
        """Compact persistent object evidence, including measured-vs-carried provenance."""
        lines = []
        faces = []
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
                if self.lift_fit is not None and self.lift_fit[0] == thing.id:
                    cube = self.lift_fit[1]
                    offset = (cube.center-self.carried[thing.id][:3, 3])*1000
                    lines.append(f"At lift, two-view RGB estimated center minus fingertips "
                                 f"{offset.round(1).tolist()} mm in world XYZ, square yaw "
                                 f"{cube.yaw:.1f} deg, side {cube.side*1000:.1f} mm, tilt ~{cube.tilt:.1f} deg. "
                                 "Tracking that offset with the hand. Verify tilt visually.")
            elif rec.moved is not None:
                lines.append(f"{label}: released at tracked center {centre}; remeasure to verify")
            else:
                if step == thing.step and getattr(thing, "top_xy", None) and is_block(thing.label):
                    faces.append(thing)
                face = (f"top face XY {thing.top_xy}, grip_yaw {thing.grip_yaw} deg "
                        f"({thing.face_source}), " if getattr(thing, "top_xy", None) else "")
                if step == thing.step and getattr(thing, "top_pixels", None):
                    face += f"projected top center in measurement pixels {thing.top_pixels}, "
                source = getattr(thing, "wrist_depth", {}).get("geometry")
                provenance = f", dimensions from {source}" if source else ""
                update = getattr(thing, "center_update", "") if step in (None, thing.step) else ""
                lines.append(f"{label}: {face}last visual center {centre}, top z={thing.top}, "
                             f"bottom z={thing.on_z}, measured at step {thing.step}{provenance} "
                             + update + getattr(thing, "depth_note", "") + getattr(thing, "floor_note", "")
                             + getattr(thing, "stack_note", ""))
        if len(faces) == 2 and not self.carried:
            a, b = faces
            delta = 1000 * np.subtract(b.top_xy, a.top_xy)
            lines.append(f"Same-pose top-face XY: {b.label} #{b.id} minus {a.label} #{a.id} "
                         f"{delta.round(1).tolist()} mm, center difference {np.linalg.norm(delta):.1f} mm. "
                         f"Top height difference {(b.top-a.top)*1000:+.1f} mm.")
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
        return thing

    def _rgb_face(self, thing):
        if self.carried or "over_shoulder" not in thing.masks:
            return None
        pairs = []
        for name in CAMERAS:
            if name not in thing.masks:
                continue
            mask, view = self.known(thing.masks[name])
            pairs.append((view, mask.pixels))
        side = float(np.median(thing.size))
        # A wrist silhouette cropped at the frame edge has no reliable extent.
        use = pairs
        if len(pairs) == 2:
            wrist = pairs[1][1]
            if wrist[[0,-1]].any() or wrist[:, [0,-1]].any():
                use = pairs[:1]
        cube = fit_cube(use, [*thing.center[:2], thing.top-side/2], side)
        if cube is None:
            return None
        if len(use) == 1 and cube.center[2] < TABLE_Z:
            thing.beam_depth_conflict = True
            thing.depth_note = ("Beam depth puts the fitted cube center below the tabletop. "
                                "Raw cloud coordinates are unreliable. Verify in another view.")
            thing.notes.insert(0, thing.depth_note)
            return None
        thing.face_source = "two-view RGB edges + depth" if len(use) == 2 else "beam RGB edges + depth"
        if len(use) == 2:
            thing.cube_side = cube.side
            thing.cube_top_z = float(cube.center[2] + cube.side/2)
        thing.top_pixels = {}
        for v, _ in use:
            pixel = v.camera.pixel([*cube.center[:2], thing.top])
            if pixel is not None:
                thing.top_pixels[v.cam] = tuple(map(round, pixel))
        colors = [color_reference(v, mask) for v, mask in pairs]
        if len(colors) == 2 and all(c is not None for c in colors):
            self.block_templates[thing.id] = (cube.side, colors)
        yaws = [self.closing_yaw(cube.rotation[:2, i]) for i in range(2)]
        return SimpleNamespace(xy=tuple(round(float(v), 4) for v in cube.center[:2]),
                               span=(cube.side, cube.side), yaws=sorted(yaws, key=abs))

    def _block_face(self, thing, pair=None):
        if thing.top < TABLE_Z:
            source = getattr(thing, "wrist_depth", {}).get("geometry") or ", ".join(thing.views)
            thing.depth_note = (f"{source} puts the top {(TABLE_Z-thing.top)*1000:.0f} mm below the table. "
                                "Depth may be background. A fresh measurement or the other view can resolve it.")
            thing.notes.insert(0, thing.depth_note)
        self.block_templates.pop(thing.id, None)
        face = self._rgb_face(thing)
        if getattr(thing, "beam_depth_conflict", False):
            # The raw cloud is the source of the contradiction, not an
            # independent fallback for this outline.
            thing.top_xy = thing.grip_yaw = thing.face_source = None
            thing.round = False
            return
        if face is None:
            face = square_top_face(self.records[thing.id].points, self.closing_yaw)
            thing.face_source = "depth"
        if face is None and pair is not None:
            beam, wrist, (estimate, _) = pair
            if estimate["geometry"] == "both":
                face = square_top_face(beam.points, self.closing_yaw)
                thing.face_source = "over_shoulder depth"
            if face is None:
                # A hole can be a side face. Prefer the depth-supported part
                # of the silhouette intersection when it already fits a square.
                observed, outline = top_outline(beam, wrist, estimate["top_z"])
                face = square_top_face(observed, self.closing_yaw)
                if face is None and len(outline) > len(observed):
                    face = square_top_face(outline, self.closing_yaw)
                thing.face_source = "estimated from both outlines"
        thing.top_xy = face.xy if face else None
        thing.round = False
        if face:
            yaws = face.yaws
            thing.face_span = tuple(map(float, face.span))
            thing.grip_yaw = yaws[0]
            thing.notes.insert(0,
                f"Square top face ({thing.face_source}) top_xy={face.xy}, span "
                f"{face.span[0]:.3f} × {face.span[1]:.3f} m. "
                f"Candidate grip yaw {yaws[0]:.1f} or {yaws[1]:.1f} degrees.")
        else:
            thing.face_source = None
            thing.grip_yaw = None
            thing.notes.append("Block face direction uncertain: inspect the outline or another view; "
                               "a square block needs jaws aligned with its faces.")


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
            failure = "连接右臂控制柜 192.168.6.7 超时（cr_create_robot 返回 3）"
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


def placement_force(contact):
    """Compare two stopped wrench readings to the same pre-descent baseline.

    The direction is in sensor coordinates. Even a persistent event can be
    side contact. This assessment never issues a motion or opens the jaws.
    """
    if contact["status"] == "early_contact":
        return {"evidence": "early_contact"}
    windows = [contact.get(k, {}) for k in ("baseline", "settled", "recheck")]
    if (contact["status"] == "feedback_unavailable"
            or ("seat_step" in contact and not contact.get("seat_samples"))
            or not all(w.get("available") and w.get("samples") == 5
                       and len(w.get("raw", ())) == 6 and np.isfinite(w["raw"]).all() for w in windows)
            or len({w.get("mode") for w in windows}) != 1):
        return {"evidence": "unavailable"}
    base, first, second = (np.asarray(w["raw"], float) for w in windows)
    delta = np.array([first - base, second - base])
    info = {"evidence": "no_crossing", "stopped_delta": delta.round(4).tolist()}
    if contact["status"] == "contact_detected":
        event = np.asarray(contact.get("raw_delta", ())[:3])
        if event.size != 3 or not np.isfinite(event).all() or not np.linalg.norm(event):
            return {"evidence": "unavailable"}
        # Report whether the original threshold crossing persists in its
        # original direction. An equally large opposite reaction is different.
        along = delta[:, :3] @ (event / np.linalg.norm(event))
        info["along_event"] = along.round(4).tolist()
        info["evidence"] = ("persistent_change" if np.all(along >= contact["threshold"])
                            else "crossing_not_sustained")
    return info


def vertical_support(review, threshold):
    """All upright C6 trials transferred load along the sensor's negative Z."""
    if review["evidence"] != "persistent_change":
        return False
    return all(-fz >= threshold and -fz > np.hypot(fx, fy)
               for fx, fy, fz, *_ in review["stopped_delta"])


def contact_note(contact):
    status = contact["status"]
    detail = {"target_reached": "travel limit only, no threshold crossing",
              "early_contact": "contact before slow finish, keep holding",
              "search_exhausted": "search limit reached without a force crossing, keep holding",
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
    if "above_seat_mm" in contact:
        values.append(f"{contact['above_seat_mm']:+.1f} mm above estimated seat")
    if "table_tip_z" in contact:
        values.append(f"estimated lowest point {(contact['table_tip_z']-TABLE_Z)*1000:.1f} mm below fingertips")
    if contact.get("search_m"):
        values.append(f"search {1000*contact['search_m']:.1f} mm to fingertip z={contact['search_limit_z']:.5f}")
    elif "search_m" in contact:
        values.append("no travel below the estimate")
    if "placement_force" in contact:
        review = contact["placement_force"]
        values.append(f"placement force: {review['evidence']}")
        if "stopped_delta" in review:
            values.append(f"two stopped force/torque deltas {review['stopped_delta']} (sensor frame)")
        if "along_event" in review:
            values.append(f"along initial force change {review['along_event']}")
        if review["evidence"] == "persistent_change":
            values.append("check both views for level seating and rule out wall or edge contact before release")
            if "support_z" in contact:
                values.append(f"for a seated 80 mm cube use robot.release_block(transit_z) once. "
                              f"Choose a clear travel height above the cube top z={contact['support_z'] + .080:.5f} m")
        else:
            values.append("support unconfirmed, keep holding, do not press for a reading")
    return ", ".join(values) + ". Move.ok describes pose only."


class C6Host(ArmHost):
    public=(*ArmHost.public, "lower_to_support", "release_block", "place_block")
    cams=CAMERAS
    aliases={"beam":"over_shoulder","head":"over_shoulder"}
    finger_stroke_m=.145
    cube_opening = .70

    def __init__(self,instruction,sam,attach,*,read_only=False,initial=None,track_cubes=False):
        self.instruction=instruction
        # The console's observation-only preset must also skip startup opening.
        self.read_only = read_only or instruction.lstrip().startswith("只观察，不移动机械臂。")
        self.live=initial if initial is not None else call_primitive({"action":"state"},"state")["state"]
        self.home_state=deepcopy(self.live)
        self.release_z=None
        self.last_released=None
        self.pick_at=self.pick_angles=self.pick_source_z=None
        self.held_force_reference=None
        self.previous_force=None
        self.last_contact=None
        self.unconfirmed_placement = None
        self.alignment_note = ""
        self.supports = {}
        self.tray_release = None
        self.clock=0
        self.failed=False
        self.attachments=[]
        self._look_views = None
        self.frame_after=0.
        self.att=attach
        session=SimpleNamespace(over=False,step=0,step_limit=None)
        tcp=np.eye(4)
        tcp[:3,:3]=rotation_of(*self.live["angles"])
        tcp[:3,3]=self.live["at"]
        super().__init__(session,{"start":{"tcp":tcp}},attach=attach)
        self.scene=C6DepthScene("",cams=list(self.cams),client=sam,check_cam=self.check_cam)
        self.scene.bind(self.views,hand=self._hand_pose)
        # A tracker failure changes perception only, never the skill mid-task.
        self.cube_trial = track_cubes
        self.preset_pending = False
        self.in_motion = False
        self.scene.grip_held = self.live["holding"]
        if track_cubes:
            self.scene.tracker = CubeTracker()

    def track_frames(self):
        """Warm the vision cache without touching SAM, the object registry or the controller."""
        last = None
        for beam, wrist in camera_pairs():
            tracker = self.scene.tracker
            step, state = self.clock, self.live
            stable = not self.in_motion and min(beam["time"], wrist["time"]) >= self.frame_after
            key = (step, beam["time"], wrist["time"], stable)
            if tracker is None:
                return
            if key == last or state["holding"]:
                continue
            last = key
            try:
                b = camera_view("over_shoulder", beam, state, step)
                w = camera_view("wrist", wrist, state, step) if stable else None
                if step == self.clock and (not stable or not self.in_motion):
                    tracker.update(b, w)
            except Exception as exc:
                self.scene.tracker = None
                emit(event="progress", text=f"方块跟踪不可用，恢复原视觉流程。{exc}")
                return

    def _tcp(self):
        return np.array(self.live["at"])

    def _hand_pose(self):
        pose = np.eye(4)
        pose[:3, :3] = rotation_of(*self.live["angles"])
        pose[:3, 3] = self._tcp()
        return pose

    def prepare_gripper(self, *, startup=True):
        """Preset the empty jaw at rest, before taking the next pickup observation."""
        if self.read_only or self.live["holding"] is not False:
            return
        current = self.live["width_m"]
        target = self.finger_stroke_m * (self.cube_opening if self.cube_trial else 1.)
        if self.cube_trial:
            # Register 644 corresponds to 101.435 mm for a 101.5 mm command.
            if abs(current - target) <= .0001:
                self.preset_pending = False
                return
            # Closing a fully open AG-105 extends the tips by about 17 mm.
            # Defer a low start until the empty arm reaches a clear hover.
            reach = JAW_RADIUS * np.cos(OPEN_ANGLE - jaw_angle(np.array([current, target])))
            if (current > target or not startup) and self.live["at"][2] - max(0., reach[1] - reach[0]) <= CUBE_TOP:
                self.preset_pending = True
                return
        elif self.live.get("fully_open", current >= self.finger_stroke_m):
            return
        emit(event="phase", text=f"空爪原地调整至 {target*1000:.1f} mm")
        grip = self._move_jaw(target * 1000)
        # Use the measured fingertip centre, including the linkage displacement.
        if startup:
            self.home_state = deepcopy(self.live)
            self.start_tcp = self._hand_pose()
        emit(event="phase", text=f"夹爪开度回读 {grip.width_m*1000:.1f} mm")
        return grip

    def views(self,cams=None):
        if self._look_views is not None:
            return self._look_views
        seen=snapshot(self.frame_after)
        times=(seen["beam"]["time"],seen["wrist"]["time"])
        if self._views is None or self._views[0]!=times:
            self._views=(times,{name:camera_view(name,seen["beam" if name=="over_shoulder" else "wrist"],self.live,self.clock) for name in self.cams})
            if self.live["holding"] and self.pick_at is not None and self.live["at"][2] > self.pick_at[2]:
                self.scene.observe_lift(self._views[1], self._hand_pose())
        return self._views[1]

    def _look(self, cams="all", *, masks=None, **options):
        """Accept look(thing), look(mask) and the list returned by find."""
        items = RR.mask_items(cams)
        if isinstance(cams, (RR.MaskList, RR.ThingList)) or (
                items and all(isinstance(i, (RR.Thing, RR.Mask)) for i in items)):
            masks = items + RR.mask_items(masks)
            cams = ("all" if any(isinstance(i, RR.Thing) for i in items)
                    else list(dict.fromkeys(i.cam for i in items)) or "all")
        if not masks:
            return super()._look(cams, **options)

        # Pin one snapshot for both the frame check and the upstream renderer.
        # A saved object may outlive its camera pose or even its exact frame.
        views = self.views()
        outlines = []
        for item in RR.mask_items(masks):
            if isinstance(item, RR.Thing):
                outlines.extend(item.masks.values())
            elif isinstance(item, RR.Mask):
                outlines.append(item)
            else:
                raise Refused("look(masks=...): use results from robot.find or robot.measure")
        current = [m for m in outlines if m.cam in views and m.seq == views[m.cam].step
                   and m.frame_id == views[m.cam].frame_id]
        self._look_views = views
        try:
            picture = super()._look(cams, masks=current, **options)
        finally:
            self._look_views = None
        if len(current) != len(outlines):
            picture.notes.append("Live images omit stale outlines. Compare the last measurement "
                                 "with current RGB to check for a change in the scene.")
        return picture

    def _advance(self, steps):
        self.clock += steps
        self.alignment_note = ""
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
        if self.cube_trial:
            state.corner_below_m = self.scene.held_block_below_fingers(self._hand_pose()) if s["holding"] else None
        return state

    def _tray_series(self, thing, name, first):
        """Reobserve a visible empty tray against the local table at the same pose."""
        mask, view = self.scene.known(thing.masks[name])
        stamp = getattr(view, "captured_at", None)
        if stamp is None:
            return ()
        samples = [first]
        # The cube trial can replace one missing depth frame while the empty
        # hand is stationary. Never discard a dissenting height or changed mask.
        for _ in range(3 if self.cube_trial else 2):
            frame = snapshot(np.nextafter(stamp, np.inf))["beam" if name == "over_shoulder" else name]
            if frame["time"] <= stamp:
                return ()
            stamp = frame["time"]
            fresh = camera_view(name, frame, self.live, self.clock)
            segments = self.scene.segment(fresh, text=thing.label)
            outline = next((s.mask for s in segments if s.score >= TEXT_MIN_SCORE
                            and iou(s.mask, mask.pixels) > SAME_IOU), None)
            if outline is None:
                return ()
            z = tray_floor(fresh, parts(outline))
            if z is None:
                if self.cube_trial:
                    continue
                return ()
            samples.append(z)
            if len(samples) == 3:
                return tuple(samples)
        return ()

    def _remember_support(self, thing, height, readings, *, tray=False, repeated_floor=None):
        """Keep exposed tray floors separate from measured block tops."""
        xy = getattr(thing, "top_xy", None) or thing.center[:2]
        previous = self.supports.get(thing.id)
        rim_only = self.cube_trial and tray and height is None
        if rim_only:
            # A rim can locate the start of a slow probe, never the seated cube.
            height = getattr(thing, "top", None)
        if height is None or not thing.size or (not readings and not rim_only and not hasattr(thing, "stack_z")):
            self.supports.pop(thing.id, None)
            return
        if previous and previous.tray == tray and np.linalg.norm(np.subtract(xy, previous.xy)) <= FLUSH_M:
            readings = {**previous.readings, **readings}
        self.supports[thing.id] = SimpleNamespace(
            key=thing.id, xy=xy, radius=min(thing.size[:2])/2, height=height, readings=readings,
            face_source=getattr(thing, "face_source", None), span=getattr(thing, "face_span", None),
            tray=tray, rim_only=rim_only, repeated_floor=repeated_floor, label=getattr(thing, "label", ""),
            stack=getattr(thing, "stack_z", None), stack_limit=getattr(thing, "stack_limit_z", None))

    def _support_at(self, support):
        xy = self.scene.held_block_xy()
        if xy is None:
            xy = self.live["at"][:2]
        matches = [s for key, s in self.supports.items()
                   if key not in self.scene.carried and support in (s.height, s.stack)
                   and np.linalg.norm(np.subtract(xy, s.xy)) < s.radius]
        return matches[0] if len(matches) == 1 else None

    def _search_distance(self, support, surface=None):
        """A measured tray floor can share a depth bias across views. A stack has its own base."""
        if surface is None:
            surface = self._support_at(support)
        if surface is None:
            return 0.
        if surface.stack == support:
            return max(0., support - surface.stack_limit)
        if self.cube_trial:
            # The support estimate controls deceleration. The lower bound
            # comes from the table and any intervening rigid cube.
            if surface.tray:
                return max(0., support - TABLE_Z)
            if cube_color(surface.label):
                return max(0., support - (TABLE_Z + CUBE_SIDE))
        if all(cam in surface.readings for cam in CAMERAS):
            low, high = min(surface.readings.values()), max(surface.readings.values())
        elif surface.tray and surface.repeated_floor is not None:
            low, high = surface.repeated_floor, support
        else:
            return 0.
        if not TABLE_Z <= low <= support <= high or high - low > MAX_SEARCH + 1e-9:
            return 0.
        # Repeated floor measurements establish the expected seat. Give the
        # force probe room even when those measurements agree exactly. Never
        # use the tabletop as the search endpoint for the top of another block.
        return min(MAX_SEARCH, support - (TABLE_Z if surface.tray else low))

    def _stack_surface(self, thing):
        """Cross-check a newly visible, seated cube against its own tray floor."""
        placed = self.tray_release
        side = getattr(thing, "cube_side", None)
        if (placed is None or placed.key != thing.id or not thing.top_xy
                or np.linalg.norm(np.subtract(thing.top_xy, placed.xy)) >= placed.radius):
            return
        if self.cube_trial and cube_color(thing.label):
            # The lower cube was seated in this tray. Its known size survives
            # a partial or biased top-face fit. Keep raw .top for observation.
            thing.stack_z = round(placed.floor + CUBE_SIDE, 5)
            thing.stack_limit_z = max(TABLE_Z, placed.limit) + CUBE_SIDE
            thing.stack_note = (f" For stacking save support_z={thing.stack_z:.5f} m "
                                f"(tray floor {placed.floor:.5f} + 0.080 m). Use top_xy for XY.")
            thing.notes.insert(0, thing.stack_note.strip())
            return
        if not side:
            return
        # The RGB outline fit and the measured tray floor plus one side give
        # independent geometric checks on a depth cloud biased by side faces.
        expected = placed.floor + side
        if abs(thing.cube_top_z - expected) > MAX_SEARCH:
            return
        thing.stack_z = round(max(expected, thing.cube_top_z), 5)
        thing.stack_limit_z = max(placed.limit + side, thing.stack_z - MAX_SEARCH)
        thing.stack_note = (f" For placement on this cube save support_z={thing.stack_z:.5f} m "
                            f"(two-view top {thing.cube_top_z:.5f}, tray floor plus side {expected:.5f}). "
                            "Save this value with top_xy before pickup.")
        thing.notes.insert(0, thing.stack_note.strip())

    def _measure(self, target, *, cams="auto"):
        thing = super()._measure(target, cams=cams)
        self.alignment_note = ""
        if not thing.found or thing.id in self.scene.carried or thing.step != self.clock:
            return thing
        if not CONTAINER.search(thing.label):
            if is_block(thing.label):
                if self.live["holding"]:
                    return self._alignment(thing, getattr(thing, "top_xy", None))
                saved = self.supports.get(thing.id)
                if saved and saved.stack is not None:
                    xy = getattr(thing, "top_xy", None) or thing.center[:2]
                    if np.linalg.norm(np.subtract(xy, saved.xy)) >= saved.radius:
                        if self.tray_release and self.tray_release.key == thing.id:
                            self.tray_release = None
                    elif not getattr(thing, "cube_side", None):
                        # A partial face through an occlusion is useful for
                        # comparison. It cannot replace the exposed base fit.
                        thing.support_z = saved.stack
                        thing.stack_note = (f" Saved exposed face of #{thing.id}: XY {saved.xy}, "
                                            f"support_z={saved.stack:.5f} m. Check for displacement "
                                            "before reusing this earlier observation.")
                        thing.notes.insert(0, thing.stack_note.strip())
                        return thing
                readings = {}
                for name, mask in thing.masks.items():
                    _, view = self.scene.known(mask)
                    points = view.points(mask.pixels)
                    if getattr(thing, "top_xy", None) and len(points) and len(top_surface(points)) >= MIN_PIXELS:
                        # Match the harness's definition of Thing.top per camera.
                        readings[name] = round(float(np.percentile(points[:, 2], HIGH_Q)), 4)
                if readings or self.cube_trial:
                    self._stack_surface(thing)
                thing.support_z = getattr(thing, "stack_z", thing.top)
                self._remember_support(thing, thing.top, readings)
            return thing
        thing.floor_z = None
        if not self.live["holding"]:
            estimates = {}
            for name, mask in thing.masks.items():
                _, view = self.scene.known(mask)
                z = tray_floor(view, mask.pixels)
                if z is not None:
                    estimates[name] = z
            series = self._tray_series(thing, *next(iter(estimates.items()))) if len(estimates) == 1 else ()
            repeated = None
            if estimates and np.ptp(series or list(estimates.values())) <= FLUSH_M + 1e-9:
                thing.floor_z = round(float(np.median(list(estimates.values()))), 4)
                if series:
                    # Slow down by the first estimate, or earlier if the later
                    # frames agree on a higher floor. Never chase a lone low pixel.
                    repeated = float(np.median(series))
                    thing.floor_z = max(thing.floor_z, repeated)
                thing.floor_note = (f"Interior floor estimate floor_z={thing.floor_z} m relative to the local "
                                    f"table {estimates}. Verify the center is empty and save before pickup.")
            else:
                thing.floor_note = (f"Interior floor unresolved {estimates}. Check the exposed floor from "
                                    "a clear view. The tray center Z, rim and underside are different surfaces.")
            if series:
                thing.floor_note += f" Same-view floor samples {series} m."
            thing.support_z = thing.floor_z
            if self.cube_trial:
                if thing.floor_z is None:
                    thing.support_z = thing.top
                    thing.floor_note += (f" Empty tray: save .support_z={thing.support_z!r} for place_block. "
                                         "This starts slow probing at rim height. The floor is unknown.")
                else:
                    thing.floor_note += f" Placement field .support_z={thing.support_z!r} (inside floor estimate)."
                thing.floor_note += " The tray's .top is the rim. Use the cube's yaw for pickup."
                if len(estimates) == 1 and not series:
                    thing.floor_note += " Single-frame estimate. Contact determines seating."
            self._remember_support(thing, thing.floor_z, estimates, tray=True, repeated_floor=repeated)
            thing.notes.insert(0, thing.floor_note)
            return thing
        return self._alignment(thing, thing.center[:2])

    def _alignment(self, thing, xy):
        block = self.scene.held_block_xy()
        saved = self.supports.get(thing.id)
        if block is None or (xy is None and saved is None):
            return thing
        # A result can survive a vertical retreat in the persistent Python
        # kernel. Never embed the observation height in a lateral correction.
        offset = self._tcp()[:2] - block
        def corrected(center):
            return tuple(map(float, (offset + center).round(5)))
        def span_text(span):
            return f", span {span[0]*1000:.0f} × {span[1]*1000:.0f} mm" if span else ""
        result = copy(thing)
        result.observed_align_xy = corrected(xy) if xy is not None else None
        result.saved_align_xy = corrected(saved.xy) if saved else None
        notes = [f"{thing.label} #{thing.id} at current yaw."]
        if xy is not None:
            notes.append(f"Current {getattr(thing, 'face_source', None) or 'center'} XY {xy}"
                         f"{span_text(getattr(thing, 'face_span', None))}, "
                         f"observed_align_xy={result.observed_align_xy}.")
        if saved:
            notes.append(f"Saved {saved.face_source or 'center'} XY {saved.xy}{span_text(saved.span)}, "
                         f"saved_align_xy={result.saved_align_xy}.")
            if xy is not None:
                change = np.linalg.norm(np.subtract(xy, saved.xy))*1000
                notes.append(f"Estimates differ by {change:.1f} mm. Check occlusion vs actual motion.")
        # The fresh estimate is still available if the base actually shifted.
        use_saved = xy is None or (saved and saved.stack is not None and not getattr(thing, "cube_side", None)
                                   and np.linalg.norm(np.subtract(xy, saved.xy)) < saved.radius)
        result.align_xy = result.saved_align_xy if use_saved else result.observed_align_xy
        if saved and saved.stack is not None:
            notes.append(f"Saved support_z={saved.stack:.5f} m if unchanged.")
        if self.cube_trial:
            notes.append("XY targets include the grasp offset. Check both views before opening. "
                         "Use saved_align_xy for an unchanged target if only a strip is visible. "
                         "Refresh after turning.")
        else:
            notes.append(f"XY correction includes the grasp offset. Suggested fingertip align_xy={result.align_xy}. "
                         "Use current travel Z only. Refresh after turning.")
        self.alignment_note = " ".join(notes)
        result.notes = [self.alignment_note, *thing.notes]
        return result

    def placement_hint(self):
        if not self.live["holding"]:
            return ""
        lines = []
        if self.pick_at is not None:
            lines.append(f"Post-close fingertips z={self.pick_at[2]:.5f} m, angles={self.pick_angles}.")
            if self.pick_source_z is not None:
                lines.append(f"Recorded pickup surface source_z={self.pick_source_z:.5f} m.")
            if self.unconfirmed_placement:
                return self.unconfirmed_placement
            elif not self.last_contact:
                if self.cube_trial:
                    if self.alignment_note:
                        lines.append(self.alignment_note)
                    lines.append("Keep pitch=90, roll=0. Verify centering and a clear vertical path in "
                                 "both views. Once aligned, call robot.place_block(source_z, support_z) "
                                 "once from here. It handles descent, force checks, release and empty retreat.")
                else:
                    lines.append(self.alignment_note or
                                 "Keep pickup tilt. Once level and aligned use robot.lower_to_support(source_z, support_z).")
                block = self.scene.held_block_xy()
                if block is not None and not self.alignment_note:
                    for key, surface in self.supports.items():
                        if surface.stack is None or key in self.scene.carried:
                            continue
                        xy = self._tcp()[:2] + np.subtract(surface.xy, block)
                        lines.append(f"If stacking on {surface.label} #{key}, at travel clearance use fingertip "
                                     f"XY ({xy[0]:.5f}, {xy[1]:.5f}) at current yaw, already adjusted for grasp. "
                                     f"Use support_z={surface.stack:.5f}.")
                if self.scene.lift_fit is not None:
                    _, cube = self.scene.lift_fit
                    if self.pick_at[2] - TABLE_Z > cube.side:
                        lines.append("Pickup was above tabletop cube height. Use the original support "
                                     "height at pickup as source_z and the requested destination as support_z.")
        else:
            tool = "place_block" if self.cube_trial else "lower_to_support"
            lines.append("Already holding without a post-close reference. pick_at and pick_angles are missing. "
                         f"{tool} needs the original grasp height. You can inspect the current scene, "
                         "but new images and state reads cannot restore the previous task's grasp record. "
                         "If this prevents placement, explain the missing reference instead of repeating measurements.")
        if self.last_contact:
            lines.append(contact_note(self.last_contact))
            if self.cube_trial and self._has_placement_force():
                lines.append("Check seating in place. If visually confirmed, release before lifting. "
                             "Otherwise hold still and finish stuck.")
        return " ".join(lines)

    def force_observation(self):
        force = dict(self.live["force"])
        if not force.get("available"):
            return force
        current = {"at": list(self.live["at"]), "angles": list(self.live["angles"]),
                   "raw": list(force["raw"])}
        if self.live["holding"]:
            if self.last_contact and "placement_force" in self.last_contact:
                baseline = self.last_contact.get("baseline", {})
                if baseline.get("available") and baseline.get("mode") == force.get("mode"):
                    delta = np.subtract(current["raw"], baseline["raw"])
                    force["raw_delta_from_before_descent"] = delta.round(4).tolist()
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
                    self.unconfirmed_placement = None
                    if self.pick_at is not None:
                        self.supports.clear()
                        self.tray_release = None
                    self.pick_at=self.pick_angles=self.pick_source_z=None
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
        self.in_motion = True
        try:
            result=call_primitive(request,"move")
            if result.get("error"):
                raise Refused("Plan not executed: "+result["error"])
            self.last_contact=result.get("contact")
            self.live=result["state"]
            if not self.live["holding"]:
                self.unconfirmed_placement = None
            self.scene.grip_held = self.live["holding"]
            self._advance(result["steps"])
        finally:
            self.in_motion = False
        return result["steps"]

    def _goto(self,xyz=None,*,by=None,pitch=None,yaw=None,roll=None,grip=None,speed=None,dry_run=False,force_delta=None,
              _placement=None):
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
            if _placement is not None:
                request["approach_speed"] = .08
                request["seat_z"], request["search_m"] = _placement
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
        if self.preset_pending and moved and reached and not s.holding and force_delta is None:
            preset = self.prepare_gripper(startup=False)
            if preset is not None:
                # Report the measured arm error before the separate jaw stroke.
                steps += preset.steps
                s = self._state()
                notes.append(f"Empty jaw preset after hover. Current gap {s.width_m*1000:.1f} mm. "
                             f"Use current fingertip position {s.at} for pickup.")
        if contact:
            moved = contact.get("arm_steps", max(0, steps - 1)) > 0
            if contact["status"] == "early_contact":
                reached = False
                why = "contact before the slow finish"
            elif contact["status"] == "feedback_unavailable":
                reached = False
                why = contact.get("sample", {}).get("reason") or "force feedback unavailable"
            elif contact["status"] in ("target_reached","search_exhausted") and not reached:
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
        """Search once from above, retaining the original seat as the reference."""
        if not self.live["holding"] or self.pick_at is None:
            raise Refused("No post-close pickup reference for this grasp")
        hand = self._hand_pose()
        if not np.allclose(rotation_of(*self.pick_angles)[2], hand[2, :3]):
            raise Refused("Grasp tilt changed. Restore the original tilt at clearance or regrasp the block.")
        source, support = float(source_z), float(support_z)
        # The model can repeat the grasp point (0.840) instead of the table
        # (0.800). Use the surface captured for this particular pickup.
        if self.pick_source_z is not None and source != self.pick_source_z:
            emit(event="phase", text=f"采用抓取时记录的支撑面 {self.pick_source_z:.5f} m，模型传入 {source:.5f} m")
            source = self.pick_source_z
        # At pickup the bottom was on the source. This already includes half
        # the block height and the grip offset. A tilted corner can hang lower.
        below = self.pick_at[2] - source
        if not np.isfinite(below) or below <= 0:
            raise Refused(f"source_z must be the support below the post-close fingertips "
                          f"z={self.pick_at[2]:.5f} m. Use the surface under the cube, not the grasp point.")
        observed = self.scene.held_block_below_fingers(hand)
        if observed is not None:
            below = max(below, observed)
        table_tip = TABLE_Z + below
        surface = self._support_at(support)
        probe_height = support
        if self.cube_trial and surface and surface.stack is not None:
            # .top and .support_z refer to the same measured base. The higher
            # estimate starts slow probing, never determines the deepest point.
            support = surface.stack
            probe_height = max(surface.height, support)
        seat = support + below
        x, y, z = self.live["at"]
        if min(source, support) < TABLE_Z:
            raise Refused(f"Support surface below the calibrated tabletop z={TABLE_Z:.3f} m")
        limit = max(table_tip, seat - self._search_distance(support, surface))
        # A fresh cube placement can begin inside the slow segment. Never
        # re-zero the force sensor on a block already resting on its support.
        start_in_probe = self.cube_trial and self.last_contact is None and not self.unconfirmed_placement
        if not np.isfinite(seat) or force_delta is None or (limit if start_in_probe else seat) >= z:
            raise Refused("Need a lower probe endpoint in metres and a positive force_delta")
        probe_start = min(z, probe_height + below)
        search = max(0., probe_start - limit)
        move = self._goto((x, y, limit), force_delta=force_delta, dry_run=dry_run,
                          _placement=(seat, search))
        move.seat_z, move.search_limit_z, move.table_tip_z = seat, limit, table_tip
        move.probe_start_z = probe_start
        move.lift_bottom_offset = observed
        if dry_run:
            move.notes.append(f"Table-equivalent fingertip z={table_tip:.5f}, estimated seat "
                              f"z={seat:.5f}, monitored search {search*1000:.1f} mm from z={probe_start:.5f} "
                              f"to z={limit:.5f}. Preview only.")
        if move.contact:
            move.contact.update(seat_z=seat, source_z=source, support_z=support, table_tip_z=table_tip, lift_bottom_offset=observed,
                                probe_start_z=probe_start, search_limit_z=limit, search_m=search,
                                above_seat_mm=(move.at[2] - seat) * 1000,
                                placement_force=placement_force(move.contact))
            surface = self._support_at(support)
            if surface and surface.tray and search and move.contact["placement_force"]["evidence"] == "persistent_change":
                # Infer a missing floor only after contact. Never propagate
                # the tray rim as the height under a second cube.
                floor = max(TABLE_Z, move.at[2] - below) if surface.rim_only else support
                move.contact["tray_floor"] = dict(xy=surface.xy, radius=surface.radius,
                                                  floor=floor, limit=limit-below)
            elif surface and not surface.tray and is_block(surface.label):
                move.contact["base_key"] = surface.key
            move.notes[-1] = contact_note(move.contact)
            if self.cube_trial and self.live["holding"] and not dry_run:
                evidence = move.contact["placement_force"]["evidence"]
                self.unconfirmed_placement = (None if evidence == "persistent_change"
                                              else self._placement_issue(move, evidence))
        return move

    @staticmethod
    def _placement_issue(move, reason):
        # Keep the explanation across observations without keeping force evidence
        # that could authorize release after the hand has moved.
        return (f"Placement unresolved ({reason}). Stopped at z={move.at[2]:.5f} m, "
                f"estimated seat z={move.seat_z:.5f}, limit z={move.search_limit_z:.5f}. "
                "Keep holding in place. Do not lift, repeat the descent or open. Finish stuck.")

    def _place_block(self, source_z, support_z, transit_z=None, *, dry_run=False):
        """One aligned descent, stopped load confirmation, release and empty retreat."""
        # The held cube can already clear the support with the fingers below
        # its future top. Only the empty retreat needs to clear that top.
        support = float(support_z)
        surface = self._support_at(support) if self.cube_trial else None
        if surface and surface.stack is not None:
            support = max(support, surface.stack)
        top = support + CUBE_SIDE
        retreat_z = self.live["at"][2] if transit_z is None else float(transit_z)
        if transit_z is None and retreat_z <= top:
            retreat_z = top + .020
        if not np.isfinite(retreat_z) or retreat_z <= top:
            raise Refused(f"Choose an absolute retreat transit_z above the seated cube top z={top:.5f} m")
        move = self._lower_to_support(source_z, support_z, dry_run=dry_run)
        if dry_run:
            return move
        contact = move.contact or {}
        force = contact.get("placement_force", {"evidence": "unavailable"})
        evidence = force["evidence"]
        result = dict(status="unconfirmed", evidence=evidence, seat_z=move.seat_z,
                      probe_start_z=move.probe_start_z, search_limit_z=move.search_limit_z,
                      stopped_z=move.at[2], search_m=contact.get("search_m", 0.),
                      holding=self.live["holding"], released=False, retreated=False)
        if move.ok and move.moved and self._has_placement_force():
            # The two stopped windows and the final pre-open sample all use
            # the original baseline. Never re-zero on a loaded block.
            state = self.dispatch("state", (), {})
            review = placement_force(dict(contact, recheck=state.force))
            result.update(holding=state.holding, recheck=review["evidence"])
            supported = all(vertical_support(r, contact["threshold"]) for r in (force, review))
            if state.holding and supported:
                opened = self._release_block(retreat_z)
                released = not self.live["holding"]
                retreated = released and isinstance(opened, tuple) and len(opened) == 3
                result.update(status="placed" if retreated else "incomplete_release",
                              holding=self.live["holding"], released=released, retreated=retreated)
                if self.live["holding"]:
                    self.unconfirmed_placement = self._placement_issue(move, result["status"])
                return result
            if not supported and review["evidence"] == "persistent_change":
                result["recheck"] = "vertical_support_unconfirmed"
        if self.live["holding"]:
            reason = result.get("recheck", evidence) if move.ok else "incomplete approach"
            self.unconfirmed_placement = self._placement_issue(move, reason)
        self.last_contact = None
        return result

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

    def _has_placement_force(self):
        force = (self.last_contact or {}).get("placement_force", {})
        return self.live["holding"] and force.get("evidence") == "persistent_change"

    def _ease_open(self):
        """Use acknowledged position targets while the pads are beside the cube."""
        start = self.clock
        if self.live["width_m"] >= .102:
            raise Refused("The jaw is already beyond the 80 mm cube release opening")
        for width in (81., 85., 90.):
            if width > self.live["width_m"] * 1000:
                self._move_jaw(width)
        grip = self._move_jaw(102.)
        # The linkage itself raises the tips. Only count subsequent arm travel.
        if not grip.holding:
            self.release_z = self.live["at"][2]
        grip.steps = self.clock - start
        return grip

    def _release_block(self, transit_z):
        """Release a supported cube, lift once, then prepare the empty jaw."""
        z = float(transit_z)
        if not self._has_placement_force():
            raise Refused("release_block needs the current lower_to_support result with persistent_change")
        top = self.last_contact["support_z"] + .080
        if not np.isfinite(z) or z <= max(top, self.live["at"][2]):
            raise Refused(f"Choose an absolute transit_z above the seated cube top z={top:.5f} m")
        opened = self._ease_open()
        if opened.holding or z <= self.live["at"][2]:
            return opened
        # Start from the measured post-open XY, not the pre-release fingertip centre.
        lift = self._goto(by=(0., 0., z - self.live["at"][2]))
        if not (lift.ok and lift.moved and lift.at[2] > top):
            return opened, lift
        ready = self._move_jaw(145. * (self.cube_opening if self.cube_trial else 1.))
        # Exclude the final linkage displacement from the retreat shown to the model.
        self.release_z += self.live["at"][2] - lift.at[2]
        return opened, lift, ready

    def _gripper(self,opening):
        if isinstance(opening,str):
            if opening not in ("open","close","closed"):raise Refused("use 'open', 'close' or 0..1")
            fraction=1. if opening=="open" else 0.
        else:fraction=float(opening)
        if not 0<=fraction<=1:raise Refused("opening is a fraction between 0 and 1")
        # Older model cells call open then goto separately. Never add arm motion
        # to a jaw-only command, even when the cube is seated.
        if fraction == 1. and self._has_placement_force() and self.live["width_m"] < .102:
            held = self.scene.records.get(next(iter(self.scene.carried))) if len(self.scene.carried) == 1 else None
            if held is not None and is_block(held.thing.label):
                opened = self._ease_open()
                opened.notes.append("Partial opening only. Withdraw vertically before full opening.")
                return opened
        return self._move_jaw(145. * fraction)

    def _move_jaw(self, width_mm):
        was_holding = self.live["holding"]
        previous_contact = self.last_contact or {}
        before = self._hand_pose()
        steps=self._execute({"action":"gripper","width_mm":max(.05,width_mm)})
        s=self._state()
        # On a missed pickup, let the model withdraw before reopening for another try.
        self.preset_pending = self.cube_trial and width_mm == 0 and not s.holding
        grip = R.Grip(s.gripper,s.width_m,s.holding,width_mm / 145.,steps,None)
        if s.holding != was_holding:
            self.held_force_reference=self.previous_force=None
            self.scene.lift_fit = None
            if (tracker := self.scene.tracker) is not None:
                tracker.reset()
        if s.holding and not was_holding:
            self.release_z = None
            self.pick_at, self.pick_angles = s.at, s.angles
            shift = ((np.asarray(s.at) - before[:3,3]) * 1000).round(1).tolist()
            grip.notes.append(f"Post-close fingertip z={s.at[2]:.5f} m, fingertip shift {shift} mm XYZ.")
            self.scene.grasped(self._hand_pose())
            # Snapshot before lift tracking changes the record. A released
            # cube must not inherit its old tabletop origin on a later grasp.
            self.pick_source_z = None
            if self.cube_trial and len(self.scene.carried) == 1:
                rec = self.scene.records[next(iter(self.scene.carried))]
                if rec.moved is None:
                    self.pick_source_z = getattr(rec.thing, "source_z", None)
            for key in self.scene.carried:
                self.supports.pop(key, None)
            if self.tray_release and self.tray_release.key in self.scene.carried:
                self.tray_release = None
        elif was_holding and not s.holding:
            held = self.scene.records.get(next(iter(self.scene.carried))) if len(self.scene.carried) == 1 else None
            self.last_released = (f"{held.thing.label} #{held.thing.id}" if held else "object")
            if self.scene.tracker is not None:
                self.scene.released_colors.update(cube_color(self.scene.records[k].thing.label)
                                                  for k in self.scene.carried)
            floor = previous_contact.get("tray_floor")
            # Keep only the matching base, never the released object's old
            # location or unrelated surfaces from an earlier placement.
            base = self.supports.get(previous_contact.get("base_key"))
            self.supports = {base.key: base} if base and base.key not in self.scene.carried else {}
            if floor and len(self.scene.carried) == 1:
                self.tray_release = SimpleNamespace(key=next(iter(self.scene.carried)), **floor)
            elif self.tray_release and self.tray_release.key not in self.supports:
                self.tray_release = None
            # Report subsequent retreat relative to the open fingers, excluding
            # the change in fingertip length during the gripper stroke itself.
            self.release_z = s.at[2]
            self.pick_at=self.pick_angles=self.pick_source_z=None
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


_INTRO="""You operate the right C6 via Fast-RUA. Follow the entire user request, including object
identity, order, destination, orientation and retreat. Examples illustrate choices. Use the current
scene and results for the actual task. Only the robot tools provide I/O. Use no filesystem, network
or direct hardware calls.

World positions are metres, +Z up, tabletop z=0.800. Image left in over_shoulder is +X.
The controlled point is the midpoint of the metal fingertips at the current opening.
Angles are degrees. Pitch 90 points down. At roll 0, yaw 0 closes along world Y.
Use the persistent python tool. Assign results to variables and print the values you need.
Group actions whose conditions can be checked in code. End the cell after a look that needs
visual judgment. The next turn has fresh pictures and state. Saved variables survive history
truncation. Measurements describe their capture time."""

_MOTION_TOOLS = """- robot.goto(xyz, pitch=..., yaw=..., roll=...) or robot.goto(by=(dx,dy,dz)) interpolates
  position and orientation together. Omitted angles stay fixed. goto and arc take speed in
  m/s (0.01 to 0.30, default 0.08). dry_run=True previews from the current pose without moving.
"""
_GRIPPER_TOOLS = """- robot.gripper("open"), robot.gripper("close") or a fraction of 0.145 m operates at rest.
  Call it separately. No grip= or gripper= argument to goto.
"""
_PLACEMENT_TOOLS = """- robot.lower_to_support(source_z, support_z) is the monitored vertical placement tool.
  It keeps holding. Decide on release in a later turn using the skill and both views.
- robot.release_block(transit_z) releases a seated 80 mm cube and withdraws vertically
  to the chosen absolute fingertip height in metres before fully opening. Use it once
  for each layer. A plain open on a seated cube eases the fingers apart without lifting.
"""
_CUBE_PLACEMENT = """- The C6 presets its empty jaw to 0.70 for pickup and after the empty retreat.
  Leave that gap unchanged until centered at grasp height, then call robot.gripper("close").
  Use a separate call at rest. No grip argument to goto.
- robot.place_block(source_z, support_z, transit_z=None) completes a vertical 80 mm cube
  placement in one call. source_z is the original surface UNDER this cube (bare table 0.800).
  Check alignment and clearance in both views first. The tool monitors
  force, slows near support, checks stopped readings, then releases and withdraws if seated.
  Start from the current aligned pose above the seat. The optional transit_z is only for
  empty retreat. Leave it unset for automatic clearance. Check result["status"].
"""
_FINISH = "- Use the separate finish tool with status and a factual summary in the user's language."
_COMMON = (_INTRO + " Check current evidence after contact.\n\n"
           "- Measure by name with robot.measure('blue cube', view='wrist') or omit view for both cameras. "
           "For a pixel box use robot.find('wrist', box=(x0, y0, x1, y1)) without text.\n"
           "- robot.state() reads the pose, angles, opening, holding and force.\n" + _MOTION_TOOLS)
SYSTEM = _COMMON + _GRIPPER_TOOLS + _PLACEMENT_TOOLS + _FINISH
_CUBE_SKILL = "cube_vertical_force"


def system_with_grasp_skill(*, track_cubes=False):
    skill = _CUBE_SKILL if track_cubes else "grasping"
    system = _COMMON + _CUBE_PLACEMENT + _FINISH if track_cubes else SYSTEM
    return system + "\n\n" + (BASE/"skills"/f"{skill}.md").read_text(encoding="utf-8")


def image_part(name,image):
    buffer=BytesIO();Image.fromarray(image).save(buffer,format="JPEG",quality=90)
    return [{"type":"text","text":name},{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+base64.b64encode(buffer.getvalue()).decode()}}]


HISTORY_HEADER = "Earlier tool results (historical only, Python variables still exist):\n"


def missing_depth_probe(result):
    """Identify pure depth queries from the executed calls, never from generated code alone."""
    if result.error or ": NONE — no depth reading" not in result.output:
        return None
    if any(c.get("error") or c["name"] not in ("to_world", "look") for c in result.calls):
        return None
    return tuple(c["args"] for c in result.calls if c["name"] == "to_world") or None


def support_field_hint(error):
    """Suggest the actual observation field. Never rewrite or replay a motion cell."""
    match = re.search(r"AttributeError: 'Thing' object has no attribute '(top_z|bottom_z)'", error or "")
    if not match:
        return None
    # Use only a simple local name from the failing expression in the traceback.
    names = re.findall(r"(?<![.\w])([A-Za-z_]\w*)\." + match[1] + r"\b", error[:match.start()])
    read = f"`print({names[-1]}.support_z)`" if names else "print the measured destination's .support_z"
    return (f"The height read failed. Next inspect the existing object only: {read}. "
            "Use .support_z saved before pickup for the tray interior or the base cube's upper face. "
            "If None, remeasure from a clear view. Tray .top is the rim. "
            "Resume from the current state without replaying previous moves.")


def measure_box_hint(result):
    """Correct a rejected keyword without retrying any part of a model cell."""
    if "Robot.measure() got an unexpected keyword argument 'box'" not in (result.error or ""):
        return None
    return ("The measurement failed. For a named object use robot.measure('blue cube', view='wrist') "
            "with the requested color, or omit view for both views. For a rectangle alone use "
            "masks = robot.find('wrist', box=(x0, y0, x1, y1)) and inspect robot.look(masks). "
            "A box does not identify the object's color. Keep earlier successful actions.")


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
    content=[part for part in content if not part.get("text","").startswith(HISTORY_HEADER)]
    if notes:
        content.append({"type":"text","text":HISTORY_HEADER+"\n".join(notes[-6:])})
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

    record_event("task", prompt=prompt, cube_tracking=host.scene.tracker is not None,
                 skill=_CUBE_SKILL if host.cube_trial else "grasping")
    release_skill = ("For a remaining stack layer, measure the exposed base now. Save target.top_xy "
                     "and target.support_z before picking the next cube. Finish if no moves remain."
                     if host.cube_trial else (BASE/"skills/after_release.md").read_text(encoding="utf-8").strip())
    initial_grip = host.prepare_gripper()
    if initial_grip is not None:
        record_event("initial_preset" if host.cube_trial else "initial_open",
                     width_m=initial_grip.width_m, steps=initial_grip.steps)
    tools=deepcopy(TOOLS)
    finish=tools[-1]["function"]
    finish["description"]="End this real-robot session when the user task is achieved or you cannot proceed. There is no automatic task success signal. Summarize the result for the user."
    finish["parameters"]["properties"]["status"]["enum"].append("done")
    finish["parameters"]["properties"]["status"]["description"]="done: the user task is complete; stuck or keep_partial: explain what remains"
    # Persist the task and tool exchanges. Attach live observations only to
    # the current request, including a retry of that same request.
    task = {"type":"text", "text":f"Task: {prompt}"}
    system = system_with_grasp_skill(track_cubes=host.cube_trial)
    messages=[{"role":"system","content":system},{"role":"user","content":[task]}]
    fresh=[task, {"type":"text","text":f"Current robot state: {host._state()}"}]
    if hint := host.placement_hint():
        fresh.append({"type":"text","text":hint})
    for name,img in host.pictures().items():
        fresh.extend(image_part(name,img))
    emit(event="phase",text="C6 方块竖直夹取 · 测力放置技能已加载" if host.cube_trial else "C6 抓取技能已加载")
    if host.live["holding"] and host.pick_at is None:
        emit(event="phase",text="本轮开始时已持物，缺少闭爪时的指尖高度和姿态，测力放置工具无法直接续放。")
    repair = None
    last_probe, repeats = None, 0
    while not stop.is_set() and not host.failed:
        query = messages[:1] if len(messages)==2 else messages.copy()
        content = fresh
        if repair:
            # Keep the last observation and successful history. Never put a
            # partial assistant call or the temporary repair hint in history.
            content = [*fresh, repair]
        query.append({"role":"user", "content":content})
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
        msg={"role":"assistant","content":reply.text or None,"tool_calls":reply.calls}
        messages.append(msg)
        host.attachments.clear()
        probe = None
        field_hint = None
        box_hint = None
        for call_id, name, args in calls:
            if name=="finish":
                emit(event="done",text=args.get("summary","任务结束"));return
            # Variables, devices and images can change without a robot clock tick.
            result=kernel.run(args["code"])
            text=result.output+("\n"+result.error if result.error else "")
            if result.error and "goto() got an unexpected keyword argument 'gripper'" in result.error:
                text += "\nC6 syntax: robot.gripper(opening) and robot.goto(xyz, ...) are separate calls. This goto did not run."
            if result.stopped or host.failed or stop.is_set():
                reason=next((c["stop"] for c in reversed(result.calls) if c.get("stop")),None)
                reason=reason or result.error or ("收到停止请求" if stop.is_set() else "执行会话已结束")
                record_event("stopped",call_id=call_id,text=text,reason=reason)
                emit(event="error" if host.failed else "done",text=f"任务已停止，{reason}")
                return
            record_event("tool_result", call_id=call_id, text=text)
            emit(event="tool_result",text=text)
            messages.append({"role":"tool","tool_call_id":call_id,"content":text[:4500] or "(no output)"})
            if hint := measure_box_hint(result):
                box_hint = hint
                # The next query already includes the current pose and pictures.
                # Keep every action and any other measurements in model history.
                if len(calls) == 1 and all(c["name"] in ("state", "look") for c in result.calls):
                    del messages[-2:]
                    if result.output.strip():
                        box_hint += "\nOutput before the rejected measurement:\n" + result.output[:4500]
            if host.cube_trial and len(calls) == 1:
                field_hint = support_field_hint(result.error)
                if field_hint and not result.calls and not result.output.strip():
                    # Keep the trace in the log, but do not feed the model a
                    # growing set of identical failed cells to imitate.
                    del messages[-2:]
            if len(calls) == 1 and (pixels := missing_depth_probe(result)):
                probe = (host.clock, args["code"], pixels)
        # The kernel ran every request. Keep the latest full pair in the model
        # context so identical failed reads cannot crowd out the last measurement.
        if probe and probe == last_probe:
            del messages[-4:-2]
            repeats += 1
        else:
            repeats = 1
        last_probe = probe
        messages=compact_conversation(messages)
        fresh=[{"type":"text","text":f"Current robot state: {host._state()}"}]
        if hint := host.placement_hint():
            fresh.append({"type":"text","text":hint})
        attached=host.attachments or [(name,v.image) for name,v in host.views().items()]
        evidence = host.scene.current_measurements(host.clock)
        if evidence:
            fresh.append({"type":"text","text":f"Latest object evidence:\n{evidence}"})
        if field_hint:
            fresh.append({"type":"text","text":field_hint})
            record_event("support_field_hint", text=field_hint)
        if box_hint:
            fresh.append({"type":"text","text":box_hint})
            record_event("measure_box_hint", text=box_hint)
        # A look or measurement can outlive the one-shot retreat reminder.
        # Keep the placement instruction visible without gating robot tools.
        if host.last_released and not host.live["holding"]:
            fresh.append({"type":"text","text":(
                f"Last release ({host.last_released}). Leave completed placements untouched. "
                "Report any error without a corrective pickup. Continue only remaining requested moves. "
                "After the final retreat, call finish now (done or keep_partial).")})
        for name,image in attached[-8:]:
            fresh.extend(image_part(name,image))
        if probe:
            hint = (f"Depth missing at one or more pixels ({repeats} consecutive attempts). "
                    "Repeating these pixels at this pose is unlikely to help. For a cube, check "
                    "the latest top_xy and projected center against RGB. A consistent two-view fit "
                    "does not require wrist depth at each pixel. If unresolved, use robot.measure(target, "
                    "cams=['over_shoulder']) or match the same corner in both views with "
                    "robot.to_world(cam, xy, pair=(other_cam, other_xy)).")
            fresh.append({"type":"text","text":hint})
            record_event("depth_hint", attempts=repeats, text=hint)
        if host.release_z is not None and not host.live["holding"]:
            dz = (host.live["at"][2] - host.release_z) * 1000
            retreat = ("Already lifted. If clear, verify now without repeating the retreat."
                       if round(dz) > 0 else "If still beside the object, withdraw vertically when clear.")
            fresh.append({"type":"text","text":f"Released. Fingertip Z change since opening: {dz:+.0f} mm. "
                          f"{retreat}\n{release_skill}"})
            # Consume this release event once. A later grasp/release sets it again.
            host.release_z = None
        if not host.cube_trial and host.live["holding"] and host.last_contact:
            evidence = host.last_contact.get("placement_force", {}).get("evidence")
            if evidence and evidence != "persistent_change":
                fresh.append({"type":"text","text":f"Placement unresolved ({evidence}). Keep the gripper "
                              "closed. A pose read or another look cannot establish load transfer. "
                              "Correct a specific error at clearance or finish stuck while holding."})
        fresh.append({"type":"text","text":f"User goal: {prompt}"})
    emit(event="done",text="任务结束")


def main(prompt):
    global primitive_session
    threads=[Thread(target=camera,args=("beam","262422302578",True),daemon=True),
             Thread(target=camera,args=("wrist","262422303690",True),daemon=True)]
    for t in threads:t.start()
    sam=client=kernel=recorder=None
    try:
        emit(event="phase",text="连接 C6 并加载本机 SAM3")
        primitive_session=PrimitiveClient()
        recorder=Thread(target=record_views,args=(primitive_session.job,),daemon=True)
        recorder.start()
        sam=LocalSAM()
        photos=[]
        host=C6Host(prompt,sam,lambda kind,image,caption:photos.append((caption,image)),
                    track_cubes=True)
        if host.scene.tracker is not None:
            worker = Thread(target=host.track_frames, name="tabletop-cubes", daemon=True)
            worker.start()
            threads.append(worker)
            emit(event="phase", text="已开启 80 mm 桌面方块跟踪")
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
        # Camera startup can outlast SAM loading during a USB reconnect.
        # Finish it before conversation() can pre-open the empty gripper.
        snapshot()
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
