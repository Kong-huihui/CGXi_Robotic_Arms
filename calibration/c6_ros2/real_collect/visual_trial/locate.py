"""Fit the wrist silhouette and cross-check head direction in the beam view."""
import argparse
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt

from perception import above_table, largest, park_cloud, shape_hints
from profiles import settings
from tracker import Tracker, silhouette, wrist


def head_pixel(mask, head):
    y, x = np.nonzero(mask)
    if not y.size:
        raise ValueError("missing wrist silhouette above the table")
    # At park, +X runs down the wrist image. Use the exposed head end.
    if head == "right":
        end = int(y.max())
        band = range(end - 68, end - 34)
        factor = -.5
    else:
        end = int(y.min())
        band = range(end + 25, end + 88)
        factor = .55
    rows = [x[y == i] for i in band]
    if not all(row.size for row in rows):
        raise ValueError("head silhouette incomplete")
    u = np.median([.5 * (row.min() + row.max()) for row in rows])
    v = end + factor * np.median([np.ptp(row) + 1 for row in rows])
    return [float(u), float(v)]


def measure(job, calibration, review=False):
    beam, hand = [np.asarray(Image.open(job / (name + "_site.png")))
                  for name in ("beam", "right_wrist")]
    depth = np.load(job / "depth_mm.npy", allow_pickle=False)
    lens = json.loads((job / "right_wrist_lens.json").read_text())
    return measure_pair(beam, hand, depth, lens, calibration, review)


def measure_pair(beam, hand, depth, lens, calibration, review=False):
    start = time.monotonic()
    if beam.shape != hand.shape or hand.shape != (480, 848, 3) or depth.shape != hand.shape[:2]:
        raise ValueError("unexpected RGB or aligned depth dimensions")
    mask = silhouette(beam)
    # When fully visible the round belly can be wider than the head.
    # Use the opposite half in that view, retaining the silhouette for side views.
    dist = distance_transform_edt(mask)
    mid = np.nonzero(mask)[1].mean()
    r,g,b = beam.astype('f').transpose(2,0,1)
    belly = largest((dist>2) & (r-b<58) & (b>96) & (r-g<42))
    if belly.sum() > .04*mask.sum():
        dist[:, (np.arange(mask.shape[1])-mid)*(np.nonzero(belly)[1].mean()-mid)>=0] = 0
    v, u = np.unravel_index(dist.argmax(), mask.shape)
    side = "left" if u > mid else "right"
    cloud = park_cloud(depth, lens, calibration)
    raw = silhouette(hand)
    hand_mask = above_table(raw, cloud)
    cx, cy = head_pixel(hand_mask, side)
    yy, xx = np.ogrid[:depth.shape[0], :depth.shape[1]]
    samples = depth[(xx - cx)**2 + (yy - cy)**2 < 18**2]
    samples = samples[np.isfinite(samples) & (samples > 0)]
    if not samples.size:
        raise ValueError("missing head depth")
    result = dict(beam_head=side, beam_uv=[int(u), int(v)], uv=[cx, cy],
                  depth_mm=float(np.median(samples)))
    if review:
        result.update(shape_hints(hand,cloud,hand_mask,beam_mask=mask,head_uv=(cx,cy)))
        if result["wrist_head"] and result["wrist_head"] != side:
            result["notes"].append("横梁和腕部给出的头朝向不一致")
        result["removed_px"] = int(np.count_nonzero(raw & ~hand_mask))
        try:
            before = head_pixel(raw, side)
        except ValueError:
            before = None
        result["raw_uv"] = before
        if before:
            result["correction_px"] = round(float(np.linalg.norm(np.subtract(before, [cx, cy]))), 2)
        result["analysis_ms"] = round(1000*(time.monotonic()-start), 2)
        return result
    tracker = Tracker(beam)
    match = tracker.track(beam)
    feature = wrist(hand)
    if not np.isfinite(match).all() or feature is None:
        raise ValueError("missing registration features")
    result.update(boxes=tracker.boxes, wrist=feature, self_registration=match.tolist())
    return result


def locate(job, calibration):
    request = json.loads((job / "request.json").read_text())
    site = settings(request["profile"], request["edge_deg"])
    report = measure(job, calibration)
    side = report["beam_head"]
    if side != site["head"]:
        raise ValueError(f"beam indicates head {side}, requested {site['head']}")
    site.update(uv=report["uv"], depth_mm=report["depth_mm"])
    for name, obj in [("registration", report), ("target", site)]:
        (job / f"{name}.json").write_text(json.dumps(obj, allow_nan=False))
    return site


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("calibration", type=Path)
    parser.add_argument("--review", action="store_true")
    args = parser.parse_args()
    if args.review:
        try:
            result = measure(args.job, args.calibration, review=True)
        except (ValueError, KeyError, OSError) as exc:
            result = dict(face="unknown", notes=[str(exc)])
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    else:
        print(locate(args.job, args.calibration))
