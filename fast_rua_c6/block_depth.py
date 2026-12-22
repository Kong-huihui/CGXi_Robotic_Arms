"""Per-observation top-face estimates for C6. Neither sensor depth map is modified."""
from dataclasses import replace

import cv2
import numpy as np

from real_scene import TABLE_Z
from rua_harness.vision.matching import MIN_PIXELS
from rua_harness.vision.rgbd import HIGH_Q, THIN_M, _group, surroundings


def is_block(label):
    return any(word in label.lower() for word in ("cube", "block", "方块", "物块"))


def tray_floor(view, pixels):
    """Estimate a visible tray floor relative to the table in the same depth frame."""
    x, y, w, h = cv2.boundingRect(pixels.astype(np.uint8))
    rows, cols = pixels.shape
    pad = max(1, min(w, h) // 8)
    if x <= pad or y <= pad or x+w+pad >= cols or y+h+pad >= rows:
        return None
    # Sample the centre separately from the walls. A hole in the outline
    # (e.g. a block covering the middle) must not shift the sample to a rim.
    middle = np.zeros_like(pixels, bool)
    middle[y+h//3:y+h-h//3, x+w//3:x+w-w//3] = True
    points = view.points(middle & pixels)
    if len(points) < MIN_PIXELS or len(points)*2 <= middle.sum():
        return None
    outside = np.zeros_like(middle)
    outside[y-pad:y+h+pad, x-pad:x+w+pad] = True
    table = surroundings([view.ring(outside)], points)
    if table is None or not table.level or table.above <= 0:
        return None
    z = points[:, 2]
    if np.percentile(np.abs(z - np.median(z)), 90) > THIN_M:
        return None
    # The sample must be below the visible rim. Reject an object on the
    # floor or a flat lid covering the whole opening.
    edges = view.points(pixels & ~middle)
    if len(edges) < MIN_PIXELS or np.percentile(edges[:, 2], HIGH_Q) <= np.median(z) + THIN_M:
        return None
    return round(TABLE_Z + table.above, 4)


def top_surface(points):
    high = np.percentile(points[:, 2], HIGH_Q)
    return points[np.abs(points[:, 2] - high) <= THIN_M]


def measured_sources(beam, wrist, estimate):
    """Give the two clouds comparable weight despite different camera magnifications."""
    if not len(wrist.points):
        wrist.points = wrist.view.points(wrist.pixels)
    # Explicit mask pairs and RGB matches can bypass the harness's 3D grouping.
    if not len(wrist.points) or len(_group([beam, wrist])) != 1:
        return [beam]
    gap = estimate["median_gap_mm"]
    if gap is None:
        return [beam]
    # The harness takes unweighted percentiles of concatenated points. Sample
    # real wrist returns across scanlines in proportion to pixel coverage and
    # Cauchy agreement with the beam's top, using its existing surface scale.
    agreement = 1 / (1 + (gap / (1000 * THIN_M)) ** 2)
    count = round(len(beam.points) * estimate["raw_fraction"] * agreement)
    if not count:
        return [beam]
    if count < len(wrist.points):
        indices = np.linspace(0, len(wrist.points) - 1, count, dtype=int)
        wrist = replace(wrist, points=wrist.points[indices])
    return [beam, wrist]


def top_outline(beam, wrist, height):
    """Intersect the two current silhouettes on the measured horizontal top plane.

    The beam sees the object from above. Remove measured side faces there,
    but keep holes that the second outline also supports. These plane points
    are for a footprint estimate only, never for the measured depth cloud.
    """
    b, w = beam.view, wrist.view
    y, x = np.nonzero(beam.pixels & ~b.robot)
    xyz = b.camera.on_plane(np.column_stack((x, y)), height)
    measured_z = b.back_project(x, y, b.depth[y, x])[:, 2]
    top = ~b.valid()[y, x] | (np.abs(measured_z - height) <= THIN_M)
    usable = top & np.isfinite(xyz).all(axis=1)
    xyz = xyz[usable]
    measured = b.valid()[y, x][usable]
    uv, depth = w.camera.project(xyz)
    rows, cols = w.depth.shape
    uv = np.rint(uv)
    visible = (depth > 0) & (uv >= 0).all(axis=1) & (uv < [cols, rows]).all(axis=1)
    x, y = uv[visible].astype(int).T
    overlap = wrist.pixels[y, x] & ~w.robot[y, x]
    both = xyz[visible][overlap]
    return both[measured[visible][overlap]], both


def project_top(beam, wrist):
    """Project only the observed footprint of a level top onto a matching wrist mask."""
    b, w = beam.view, wrist.view
    if b.step != w.step or len(beam.points) < MIN_PIXELS:
        return None
    # The camera workers publish every fifth 30 Hz frame. Avoid pairing a
    # stale camera with the other camera after an interrupted stream.
    if abs(getattr(b, "captured_at", 0.) - getattr(w, "captured_at", 0.)) > 5 / 30:
        return None
    # A few isolated beam pixels cannot establish a top surface.
    if 2 * (b.valid() & ~b.robot & beam.pixels).sum() <= beam.pixels.sum():
        return None
    raw = w.valid() & ~w.robot & wrist.pixels
    area = np.count_nonzero(wrist.pixels)
    if not area or raw.sum() == area:
        return None
    top = top_surface(beam.points)
    if len(top) < MIN_PIXELS:
        return None
    height = float(np.median(top[:, 2]))
    footprint = top.copy()
    footprint[:, 2] = height
    uv, depth = w.camera.project(footprint)
    if np.any(depth <= 0) or not np.isfinite(uv).all():
        return None
    hull = cv2.convexHull(uv.astype(np.float32))
    if cv2.contourArea(hull) < MIN_PIXELS:
        return None
    projected = np.zeros_like(w.depth, dtype=np.uint8)
    rows, cols = projected.shape
    frame = np.array([[0, 0], [cols-1, 0], [cols-1, rows-1], [0, rows-1]], np.float32)
    visible_area, clipped = cv2.intersectConvexConvex(frame, hull)
    if visible_area < MIN_PIXELS:
        return None
    cv2.fillConvexPoly(projected, np.rint(clipped).astype(np.int32), 1)
    inside = projected.astype(bool) & wrist.pixels & ~w.robot
    # Require a majority of the visible projection, not just an edge crossing.
    if inside.sum() < MIN_PIXELS or 2 * inside.sum() <= projected.sum():
        return None
    ys, xs = np.nonzero(inside)
    xyz = w.camera.on_plane(np.column_stack((xs, ys)), height)
    _, estimate = w.camera.project(xyz)
    measured = raw[ys, xs]
    inferred = ~measured & np.isfinite(estimate) & (estimate > 0)
    if not inferred.any():
        return None
    # Report a real hole near the mask centroid, never a fabricated object centre.
    cy, cx = np.mean(np.nonzero(wrist.pixels), axis=1)
    i = np.argmin(np.where(inferred, (xs - cx)**2 + (ys - cy)**2, np.inf))
    shared = measured & np.isfinite(estimate) & (estimate > 0)
    gap = np.abs(w.depth[ys[shared], xs[shared]] - estimate[shared])
    estimates = np.zeros_like(w.depth, dtype=np.float32)
    estimates[ys[inferred], xs[inferred]] = estimate[inferred]
    summary = dict(pixel=(int(xs[i]), int(ys[i])), estimated_m=round(float(estimate[i]), 4),
                   xyz=tuple(round(float(v), 4) for v in xyz[i]), top_z=round(height, 4),
                   raw_fraction=round(float(raw.sum() / area), 4),
                   coverage=round(float((raw.sum() + inferred.sum()) / area), 4),
                   median_gap_mm=round(float(np.median(gap)) * 1000, 1) if len(gap) else None)
    return summary, estimates
