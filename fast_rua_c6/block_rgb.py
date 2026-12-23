"""Use calibrated RGB silhouettes to refine a square block's pose, without changing depth."""
from dataclasses import dataclass
from itertools import product

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation


# A convex outline is described by its tangent lines. Project all eight corners
# so a side visible in an oblique view is not counted as part of the top.
_CORNERS = np.array(list(product((-.5, .5), repeat=3)))
_ANGLES = np.deg2rad(np.arange(0, 360, 10))
_NORMALS = np.stack((np.cos(_ANGLES), np.sin(_ANGLES)))


@dataclass
class Cube:
    center: np.ndarray
    side: float
    rotation: np.ndarray

    @property
    def yaw(self):
        x, y = self.rotation[:2, 0]
        return float((np.degrees(np.arctan2(y, x)) + 45) % 90 - 45)

    @property
    def tilt(self):
        return float(np.degrees(np.arccos(np.clip(self.rotation[2, 2], -1, 1))))

    def below_fingers(self, lift_hand, hand):
        """Distance down from the fingertips to the lowest corner of the held cube."""
        # Rotate both the centre offset and the axes from the lift observation.
        vertical = hand[2, :3] @ lift_hand[:3, :3].T
        center_z = vertical @ (self.center - lift_hand[:3, 3])
        half_height = self.side * .5 * np.abs(vertical @ self.rotation).sum()
        return float(half_height - center_z)


def _projector(cam):
    k = np.array([[cam.fx, 0, cam.cx], [0, cam.fy, cam.cy], [0, 0, 1.]])
    r = np.diag([1, -1, -1]) @ cam.pose[:3, :3].T
    return k @ np.column_stack((r, -r @ cam.position))


def _outline(image, mask):
    """Snap segmentation boundaries to nearby RGB edges, ignoring interior texture."""
    contours, _ = cv2.findContours(mask.astype('uint8'), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    points = contour[:, 0]
    x, y, w, h = cv2.boundingRect(contour)
    if min(w, h) < 8 or not x or not y or x+w == image.shape[1] or y+h == image.shape[0]:
        return None
    left, top = max(0, x-4), max(0, y-4)
    crop = image[top:y+h+4, left:x+w+4]
    gray = cv2.GaussianBlur(cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY), (3, 3), 0)
    ys, xs = np.nonzero(cv2.Canny(gray, 15, 40))
    if not len(xs):
        return None
    candidates = np.column_stack([xs+left, ys+top])
    dist, idx = cKDTree(candidates).query(points)
    match = dist <= 2.5
    if match.sum() < len(points)*.25:
        return None
    points[match] = candidates[idx[match]]
    return (points @ _NORMALS).max(axis=0)


def fit_cube(pairs, center, side, *, hand=None):
    """Use paired views, or a complete beam silhouette with depth for an upright block."""
    if len(pairs) == 2:
        (beam, _), (wrist, _) = pairs
        if beam.step != wrist.step or abs(getattr(beam, 'captured_at', 0.) -
                                          getattr(wrist, 'captured_at', 0.)) > 5/30:
            return None
    elif hand is not None or len(pairs) != 1 or pairs[0][0].cam != "over_shoulder":
        return None
    center = np.asarray(center, float)
    if not np.isfinite(center).all() or not np.isfinite(side) or side <= 0:
        return None
    targets = [_outline(v.image, mask) for v, mask in pairs]
    if any(x is None for x in targets):
        return None
    targets = np.stack(targets)
    cameras = np.stack([_projector(v.camera) for v, _ in pairs])
    # Normalize by each silhouette's diameter so one camera cannot dominate.
    diameters = np.median(targets[:, :18] + targets[:, 18:], axis=1)
    if min(diameters) <= 0 or np.min(cameras[:, 2] @ np.r_[center, 1.]) <= side:
        return None
    if hand is not None:
        fingers = hand[:3, 1]
        yaw = np.arctan2(-fingers[0], fingers[1])
        # The fingers occlude the upper side in beam and lower side in wrist.
        hidden = np.stack([-_NORMALS[1], _NORMALS[1]]) > .1

    def residual(p):
        if hand is None:
            rotation = Rotation.from_euler("z", p[3]).as_matrix()
            length = p[4]
            # Use the depth top and size as soft evidence, not a fixed cube size.
            prior = np.r_[(p[:2]-center[:2])/.012, (p[2]-center[2]+(length-side)/2)/.004,
                          (length-side)/.008]
        else:
            rotation = Rotation.from_euler("ZYX", p[3:]).as_matrix()
            length = side
            # Parallel jaws centre the object along the closing axis. Rotation
            # about that axis is less certain and must come from the views.
            prior = np.r_[(p[:3]-center)/.025, p[4]/.45,
                          (rotation[:, 1]-fingers)/.03, (p[:3]-hand[:3, 3]) @ fingers/.001]
        corners = (_CORNERS * length) @ rotation.T + p[:3]
        uv = corners @ cameras[:, :, :3].transpose(0, 2, 1) + cameras[:, None, :, 3]
        projected = uv[:, :, :2] / np.maximum(uv[:, :, 2:], 1e-6)
        e = ((projected @ _NORMALS).max(axis=1) - targets) / diameters[:, None] * 100
        if hand is not None:
            e[hidden & (e > 0)] *= .14
        return np.r_[e.ravel(), prior*3]

    # Square symmetry gives several local minima, especially near the diagonal.
    seeds = [[*center, a, side] if hand is None else [*center, yaw, a, 0.]
             for a in np.deg2rad([0., 30., -30.])]
    best = min((least_squares(residual, p, loss='soft_l1', f_scale=3., max_nfev=18)
                for p in seeds), key=lambda fit: fit.cost)
    p = best.x
    # Do not replace a depth estimate when the two silhouettes disagree.
    errors = np.abs(best.fun[:targets.size]).reshape(targets.shape)
    if not np.isfinite(p).all() or np.max(np.median(errors, axis=1)) > 6:
        return None
    if hand is None:
        if p[4] <= 0:
            return None
        return Cube(p[:3], float(p[4]), Rotation.from_euler("z", p[3]).as_matrix())
    return Cube(p[:3], float(side), Rotation.from_euler("ZYX", p[3:]).as_matrix())


def color_reference(view, mask):
    """Measure the object's colour separately in each camera at pickup."""
    h, s, v = cv2.cvtColor(view.image, cv2.COLOR_RGB2HSV)[np.asarray(mask, bool)].T
    if not len(h) or np.median(s) < 55:
        return None
    hue = np.mean(np.exp(1j * (h * (np.pi / 90))))
    if abs(hue) < .8:
        return None
    return np.angle(hue)*90/np.pi, np.median(s), np.median(v)


def held_mask(view, color, center, side):
    """Associate a coloured component locally at the predicted grasp, without another SAM call."""
    pix, depth = view.camera.project([center])
    if not np.isfinite(pix).all() or not np.isfinite(depth[0]) or depth[0] <= side:
        return None
    size = side * view.camera.fx / depth[0]
    left, top = np.maximum(0, np.floor(pix[0]-1.4*size)).astype(int)
    right, bottom = np.minimum(view.depth.shape[::-1], np.ceil(pix[0]+1.4*size)).astype(int)
    if right <= left or bottom <= top:
        return None
    roi = np.s_[top:bottom, left:right]
    crop = view.image[roi]
    h, s, v = cv2.split(cv2.cvtColor(crop, cv2.COLOR_RGB2HSV))
    hue, sat, val = color
    diff = (h.astype(float) - hue + 90) % 180 - 90
    keep = (abs(diff) < 6) & (s > sat*.63) & (v > val*.35) & ~view.robot[roi]
    # Split a touching tape strip on the close-up view.
    if view.cam == "wrist":
        keep &= abs(diff) < 2.5
        edge = cv2.Canny(cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY), 22, 52)
        keep &= cv2.dilate(edge, np.ones((3, 3), 'uint8')) == 0
    radius = max(1, round(size*.04))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))
    keep = cv2.morphologyEx(keep.astype('uint8'), cv2.MORPH_OPEN, kernel)
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(keep)
    if n <= 1:
        return None
    area = stats[1:, cv2.CC_STAT_AREA] / size**2
    dist = np.linalg.norm(centroids[1:]+[left, top]-pix, axis=1)/size
    k = np.argmin(dist + .25*abs(np.log(area)))
    if area[k] < .45 or dist[k] > .75:
        return None
    out = np.zeros_like(view.robot)
    out[roi] = labels == k+1
    return out
