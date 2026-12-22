"""Local, optional RGB-D tracker for the yellow and blue 80 mm tabletop cubes.

Only observations are cached. A query always has to match the current image pair.
Robot control and the harness object registry stay on the calling thread.
"""
from collections import deque
from dataclasses import dataclass, replace
import re
from threading import Lock

import cv2
import numpy as np
from scipy.optimize import least_squares

from block_rgb import _CORNERS, _NORMALS, _outline, _projector
from real_scene import TABLE_Z


SIDE = .080
TOP = TABLE_Z + SIDE
BEAM = "over_shoulder"
COLORS = ("yellow", "blue")


def cube_color(label):
    """Leave other objects and more specific queries to the open vocabulary detector."""
    match = re.fullmatch(r"(?:the )?(yellow|blue) (?:cube|block)", label.strip().lower())
    if match:
        return match[1]
    match = re.fullmatch(r"([黄蓝])色?(?:的)?(?:方块|物块|立方体)", label.strip())
    if match:
        return "yellow" if match[1] == "黄" else "blue"


@dataclass
class Estimate:
    xy: np.ndarray
    yaw: float
    masks: dict
    error: float
    depth_views: int
    count: int = 1


def _regions(view):
    h, s, v = cv2.split(cv2.cvtColor(view.image, cv2.COLOR_RGB2HSV))
    colors = {"yellow": (h >= 9) & (h <= 32) & (s > 165) & (v > 94),
              "blue": (h >= 96) & (h <= 134) & (s > 100) & (v > 30)}
    result = {}
    for color, pixels in colors.items():
        # Remove narrow tape bridges before measuring the whole visible silhouette.
        core = cv2.morphologyEx((pixels & ~view.robot).astype('uint8'), cv2.MORPH_OPEN,
                                np.ones((5, 5), 'uint8'))
        n, ids, stats, centers = cv2.connectedComponentsWithStats(core)
        regions = []
        for i in range(1, n):
            x, y, w, height, area = stats[i]
            if (min(w, height) < 12 or area < w * height * .55 or x == 0 or y == 0
                    or x+w == pixels.shape[1] or y+height == pixels.shape[0]):
                continue
            component = (ids[y:y+height, x:x+w] == i).astype('uint8')
            hull = cv2.convexHull(cv2.findNonZero(component))
            if area < .88 * cv2.contourArea(hull):
                continue  # A gripper cutting into the outline biases the centre.
            regions.append((centers[i], ids == i))
        result[color] = regions
    return result


def _fit(pairs, seed, hidden_bottom=False):
    """Minimise edge reprojection error on the known support, in both cameras at once."""
    lines, matrices, clouds, masks = [], [], [], {}
    for view, mask in pairs:
        line = _outline(view.image, mask)
        if line is None:
            return None
        lines.append(line)
        matrices.append(_projector(view.camera))
        masks[view.cam] = mask
        # Real points only. Missing depth is not filled with the table height.
        cloud = view.points(mask)
        if len(cloud) >= 16:
            points = cloud[::max(1, len(cloud)//100)]
            local = points[np.linalg.norm(points[:, :2] - seed, axis=1) < SIDE]
            if len(local) >= 12:
                clouds.append(local)
    lines, matrices = np.array(lines), np.array(matrices)
    span = np.median(lines[:, :18] + lines[:, 18:], axis=1)
    if np.any(span <= 0):
        return None
    corners = _CORNERS * SIDE
    valid = [p for p in clouds if TABLE_Z + .035 < np.percentile(p[:, 2], 90) < TOP + .035]
    if clouds and not valid:
        return None
    # Subsample each real cloud independently. Distances to the nearest box face
    # contribute without treating the visible side's centroid as the object centre.
    depth = [p[::max(1, len(p)//20)] for p in valid]
    hidden = _NORMALS[1] > .1

    def residual(p):
        c, s = np.cos(p[2]), np.sin(p[2])
        axes = np.array([[c, s, 0.], [-s, c, 0.], [0., 0., 1.]])
        centre = [p[0], p[1], TOP-SIDE/2]
        world = corners @ axes + centre
        pixels = world @ matrices[:, :, :3].transpose(0, 2, 1) + matrices[:, None, :, 3]
        uv = pixels[:, :, :2] / pixels[:, :, 2:].clip(1.e-6)
        errors = ((uv @ _NORMALS).max(axis=1) - lines) / span[:, None] * 100
        # A nearer cube can hide the bottom edge in the fixed camera. It is
        # evidence that the object extends at least this far, not a visible edge.
        if hidden_bottom:
            errors[0, hidden] = np.minimum(errors[0, hidden], 0.)
        return np.concatenate([errors.ravel()] + [
            (np.abs((pts-centre) @ axes.T).max(axis=1)-SIDE/2) / .005 for pts in depth])

    candidates = [least_squares(residual, [*seed, a], loss="soft_l1", f_scale=2.,
                                max_nfev=12) for a in (0., .52, -.52)]
    fit = min(candidates, key=lambda f: f.cost)
    xy = fit.x[:2]
    error = np.sqrt(np.mean(fit.fun[:lines.size].reshape(lines.shape)**2, axis=1)).max()
    if not np.isfinite(error) or error > 6.:
        return None
    return Estimate(xy, float((np.degrees(fit.x[2])+45) % 90-45), masks, float(error), len(valid))


def _candidates(view, regions, color):
    for mid, mask in regions[color]:
        center = view.camera.on_plane([mid], TABLE_Z+SIDE/2)[0]
        if not np.isfinite(center).all():
            continue
        _, depth = view.camera.project([center])
        if depth[0] < SIDE:
            continue
        size = SIDE * view.camera.fx / depth[0]
        if not .6 < mask.sum()/size**2 < 2.2:
            continue
        bottom = view.cam == BEAM and any(
            (mask[:-5] & front[5:]).sum() > .5*size
            for other in COLORS if other != color for _, front in regions[other])
        match = _fit([(view, mask)], center[:2], bottom)
        if match is not None:
            yield match, bottom


def locate(beam, wrist=None):
    """Use the fixed view for association, or a complete wrist outline if occluded."""
    regions = _regions(beam)
    wrist_regions = _regions(wrist) if wrist is not None else {}
    found = {}
    for color in COLORS:
        picks = list(_candidates(beam, regions, color))
        if not picks and wrist is not None:
            single = list(_candidates(wrist, wrist_regions, color))
            if len(single) == 1:
                found[color] = single[0][0]
            continue
        if len(picks) != 1:
            continue
        block, bottom = picks[0]
        found[color] = block
        if wrist is None:
            continue
        uv, depth = wrist.camera.project([[*block.xy, TABLE_Z+SIDE/2]])
        if depth[0] < SIDE:
            continue
        size = SIDE * wrist.camera.fx / depth[0]
        near = [mask for mid, mask in wrist_regions[color] if np.linalg.norm(mid-uv[0]) < .6*size
                and .6 < mask.sum()/size**2 < 2.2]
        if len(near) == 1:
            pair = _fit([(beam, block.masks[BEAM]), (wrist, near[0])], block.xy, bottom)
            if pair is not None:
                found[color] = pair
    return found


class CubeTracker:
    """Short per-colour histories, with a separate cache for explicit single-camera requests."""
    def __init__(self):
        self.lock = Lock()
        self.history = {}
        self.cache = {}

    def reset(self):
        with self.lock:
            self.history.clear()
            self.cache.clear()

    def update(self, beam, wrist=None):
        if wrist is not None and (beam.step != wrist.step or
                abs(beam.captured_at-wrist.captured_at) > 5/30):
            wrist = None
        key = (beam.step, beam.frame_id, wrist.frame_id if wrist else None)
        paired = wrist is not None
        with self.lock:
            last = self.cache.get(paired)
            if last is not None and last[0] == key:
                return last[1]
            found = locate(beam, wrist)
            for color in COLORS:
                mode = (paired, color)
                if color not in found:
                    self.history.pop(mode, None)
                    continue
                obs = found[color]
                stamp = beam.captured_at
                recent = self.history.setdefault(mode, deque(maxlen=5))
                if recent:
                    old, prev = recent[-1]
                    # Motion, a change of view or a discontinuity starts a new estimate.
                    delta = abs((obs.yaw-prev.yaw+45)%90-45)
                    if (stamp <= old or stamp-old > .5 or obs.masks.keys() != prev.masks.keys()
                            or np.linalg.norm(obs.xy-prev.xy) > .006 or delta > 6):
                        recent.clear()
                recent.append((stamp, obs))
                weights = [(1+o.depth_views)/(1+o.error**2) for _, o in recent]
                xy = np.average([o.xy for _, o in recent], axis=0, weights=weights)
                yaw = np.angle(np.average([np.exp(4j*np.radians(o.yaw)) for _,o in recent],
                                          weights=weights), deg=True)/4
                found[color] = replace(obs, xy=xy, yaw=float(yaw), count=len(recent))
            self.cache[paired] = key, found
            return found
