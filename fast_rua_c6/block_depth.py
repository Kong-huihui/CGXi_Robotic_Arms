"""Per-observation top-face estimates for C6. Neither sensor depth map is modified."""
import cv2
import numpy as np

from rua_harness.vision.matching import MIN_PIXELS
from rua_harness.vision.rgbd import HIGH_Q, THIN_M


def is_block(label):
    return any(word in label.lower() for word in ("cube", "block", "方块", "物块"))


def top_surface(points):
    high = np.percentile(points[:, 2], HIGH_Q)
    return points[np.abs(points[:, 2] - high) <= THIN_M]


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
