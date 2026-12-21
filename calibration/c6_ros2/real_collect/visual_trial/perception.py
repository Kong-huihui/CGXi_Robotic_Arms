"""Fast RGB-D diagnostics at the C6 park pose. No cabinet or camera imports."""
import json
from pathlib import Path

import numpy as np
from scipy import ndimage as nd


def park_cloud(depth, lens, calibration):
    """Same inverse Brown-Conrady rays as plan.py, in mm at the nominal park pose.

    Only for silhouette cleanup and angle hints. plan.py still uses the fresh
    link-6 transform from the robot snapshot for the actual grasp coordinates.
    """
    mount = np.asarray(json.loads(Path(calibration).read_text())["camera_to_link6"])
    # Right link 6 at the calibrated open park TCP (-30, -338, 1020 mm).
    link = np.array([[0., 1., 0., -.030], [1., 0., 0., -.338],
                     [0., 0., -1., 1.274554], [0., 0., 0., 1.]])
    cam = link @ mount
    v, u = np.ogrid[:depth.shape[0], :depth.shape[1]]
    x, y = (u-lens["cx"])/lens["fx"], (v-lens["cy"])/lens["fy"]
    k1, k2, p1, p2, k3 = lens["coefficients"]
    rr = x*x + y*y
    a = 1 + rr*(k1 + rr*(k2 + rr*k3))
    dx = x*a + 2*p1*x*y + p2*(rr+2*x*x)
    dy = y*a + p1*(rr+2*y*y) + 2*p2*x*y
    return np.stack([1000*t + depth*(rx*dx - ry*dy - rz)
                     for rx, ry, rz, t in cam[:3]], axis=-1)


def largest(mask):
    labels, n = nd.label(mask)
    if not n:
        return np.zeros_like(mask, dtype=bool)
    return labels == 1 + np.argmax(np.bincount(labels.ravel())[1:])


def above_table(mask, xyz):
    # Remove orange patches near the table, wherever they occur. A square
    # opening preserves tape corners and excludes thin noisy depth borders.
    z = xyz[..., 2]
    on_table = nd.binary_opening(mask & (z > 770) & (z < 820),
                                 structure=np.ones((3, 3), bool), iterations=2)
    return largest(mask & ~on_table)


def shape_hints(hand, xyz, mask, *, beam_mask=None, head_uv=None):
    """Use a single connected raised object including its pale belly.

    At park the near fingers can hide the feet. In that case use the
    beam for object extent and wrist depth for the visible face and axis.
    """
    z = xyz[..., 2]
    labels, n = nd.label((z > 820) & (z < 915))
    overlap = np.bincount(labels[mask], minlength=n+1)[1:]
    if not n or not overlap.any():
        return dict(face="unknown", wrist_head=None, edge_deg=None,
                    notes=["没有与橙色轮廓重叠的立体目标"])
    obj = labels == (1 + np.argmax(overlap))
    x, y, _ = xyz[obj].T
    length = float(np.ptp(np.percentile(x, [2, 98])))
    width = float(np.ptp(np.percentile(y, [2, 98])))
    r, g, b = hand.astype('f').transpose(2, 0, 1)
    brown = largest(obj & (g < 80) & (b < 75) & (r < 143) & (r > g*1.38) & (r > b*1.8))
    pale = obj & (r-g < 42) & (b > 96) & (r-b < 58)
    belly = largest(pale)
    # Brown claws can look like pupils. Look for the embroidered light rim,
    # then compare the eye end with the much larger pale belly at the other end.
    ring = nd.binary_dilation(brown, iterations=6)
    rim = int((ring & pale & ~belly).sum())
    eye_seen = brown.sum() > .008*len(x) and rim > .15*brown.sum()
    belly_seen = belly.sum() > .04*len(x)
    side = None
    if eye_seen and belly_seen:
        delta = float(xyz[brown, 0].mean() - xyz[belly, 0].mean())
        if abs(delta) > 46:  # nominal centre-to-head offset, mm
            side = "left" if delta < 0 else "right"
    partial=False
    beam_span=None
    if length<120 and beam_mask is not None and head_uv is not None and brown.any():
        # Require a visible pupil at the head, a pale rim and a separate
        # warm white belly fragment on the other side of the neck. The
        # forearm can hide most of that fragment from the depth camera.
        u,v=head_uv
        ey,ex=nd.center_of_mass(brown)
        at_eye=np.hypot(ex-u,ey-v)<np.ptp(np.nonzero(mask)[1])/2
        eye_seen=bool(at_eye and brown.sum()>.008*len(x) and (ring & pale).sum()>.15*brown.sum())
        dx=xyz[...,0]-xyz[brown,0].mean()
        patch=largest(pale & ~ring & (r>g) & (g>b) & (abs(dx)>46))
        belly_seen=bool(patch.any() and patch.sum()>.15*brown.sum())
        # +X is down in the wrist image. The bottom mask edge must
        # actually meet a dark jaw, rather than end on an empty table.
        bottom=np.nonzero(mask)[0].max()
        jaw=(r<100)&(g<100)&(b<100)
        clipped=bool((nd.binary_dilation(mask,iterations=4)&jaw)[bottom-4:bottom+5].any())
        # Approximate scale at the pickup zone, not a beam extrinsic.
        beam_span=float(np.ptp(np.nonzero(beam_mask)[1])*.98*1000/427.26)
        if eye_seen and belly_seen and clipped and 120<=beam_span<=225:
            side='left' if dx[patch].mean()>0 else 'right'
            partial=True
    notes = []
    if not side:
        notes.append("眼睛和白肚皮未能共同确认仰姿")
    # Approximately 18 x 11 cm. Avoid assigning a direction to a visible
    # head alone, merged objects or a depth component cut at the image edge.
    angle = None
    if (120 <= length <= 225 or partial) and 65 <= width <= 155:
        dx = x - x.mean()
        slope = np.dot(dx, y-y.mean()) / np.dot(dx, dx)
        angle = round(float(np.degrees(np.arctan(slope))), 1)
        if abs(angle) > 15:
            notes.append("估计角度超出 ±15°，需看原图")
    else:
        notes.append("可见长宽与整只奶龙不符，可能被遮挡或粘连")
    return dict(face="up" if side else "unknown", wrist_head=side, edge_deg=angle,
                wrist_occluded=partial,beam_span_mm=None if beam_span is None else round(beam_span,1),
                visible_span_mm=[round(length, 1), round(width, 1)],
                eye_seen=bool(eye_seen), belly_seen=bool(belly_seen), notes=notes)
