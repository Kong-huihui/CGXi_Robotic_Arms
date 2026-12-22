#!/usr/bin/python3 -B
"""Historical scene diagnostics and per-process timings. No hardware or controller code."""
import os
os.environ["OPENBLAS_NUM_THREADS"] = "1"

from pathlib import Path
import tempfile
import time

import numpy as np
from PIL import Image

from prepare import CALIBRATION, CHECK, ROOT, inspect_scene, read, write
from locate import measure
from placement import Zone, agrees, saved
from perception import above_table, park_cloud, shape_hints
from tracker import silhouette


def cases():
    for name, side in [("direct.xKhTpk2t", "left"), ("live_start.uYUqjT9w", "right"),
                       ("vision.BPyOlMrM", "right"), ("trial.q0184or0", "left"),
                       ("trial.4n76qnxl", "left")]:
        yield CHECK / name, side
    data = ROOT / ".isaacsim-local/real-data/nailong_20261218_DjUklKPy"
    for name in ("run01", "probe"):
        yield data / name, "left"


def verify():
    samples = list(cases())
    cold = [inspect_scene(folder) for folder, _ in samples]
    warm = []
    # Allow initial imports, ndimage and array allocation to finish before timing.
    measure(samples[0][0], CALIBRATION, review=True)
    for _ in range(3):
        for (folder, side), reference in zip(samples, cold):
            start = time.monotonic()
            report = measure(folder, CALIBRATION, review=True)
            warm.append(time.monotonic() - start)
            assert report["beam_head"] == report["wrist_head"] == side
            assert report["face"] == "up"
            for key in ("uv", "depth_mm", "edge_deg", "notes", "face", "beam_head", "wrist_head"):
                assert report[key] == reference[key], key
            if (folder / "target.json").exists():
                prior = read(folder / "target.json")
                assert report["uv"] == prior["uv"]
                assert report["depth_mm"] == prior["depth_mm"]
    assert cold[3]["uv"] == cold[4]["uv"] == [436.0, 173.85]
    assert cold[3]["correction_px"] > 10 and cold[4]["correction_px"] > 10
    assert abs(cold[3]["edge_deg"]-4) < 1 and abs(cold[4]["edge_deg"]-4) < 1
    assert abs(cold[2]["edge_deg"]) > 15 and cold[2]["notes"]

    # Other end of the table and unknown depth. Nothing here edits real images.
    mask = np.zeros((320, 600), dtype=bool)
    mask[160:260, 430:530] = True
    xyz = np.zeros((*mask.shape, 3))
    xyz[..., 2] = 800
    xyz[mask, 2] = 892
    joined = mask.copy()
    joined[205:230, 520:567] = True
    np.testing.assert_array_equal(above_table(joined, xyz), mask)
    wrist = CHECK / "pronepick.qRymbhrS"
    hand = np.asarray(Image.open(wrist / "live.png"))
    cloud = park_cloud(np.load(wrist / "depth.npy"), read(samples[0][0] / "right_wrist_lens.json"), CALIBRATION)
    prone = shape_hints(hand, cloud, above_table(silhouette(hand), cloud))
    assert prone["face"] == "unknown" and prone["edge_deg"] is None
    assert shape_hints(hand, cloud*np.nan, silhouette(hand))["face"] == "unknown"
    # Two independent takes at the same placement, feet hidden by the jaws.
    zone=Zone.calibrate(CHECK/'trial.8mnoucyo')
    partial=[]
    for name in ('trial.icye2f_o','camera.occlusion.8BEob0y9'):
        beam,hand,depth,lens=saved(CHECK/name)
        site=zone.observe(beam,hand,depth,lens)
        info=measure(CHECK/name,CALIBRATION,review=True)
        assert info['wrist_occluded'] and info['visible_span_mm'][0]<120
        assert site['face']=='up' and site['head']=='left' and not info['notes']
        cloud=park_cloud(depth,lens,CALIBRATION)
        mask=above_table(silhouette(hand),cloud)
        assert shape_hints(hand,cloud,mask)['face']=='unknown'
        assert zone.observe(np.zeros_like(beam),hand,depth,lens) is None
        partial.append(site)
    assert agrees(*partial)
    assert measure(CHECK/'trial.lmkj53gi',CALIBRATION,review=True)['face']=='unknown'
    output = Path(tempfile.mkdtemp(dir=CHECK, prefix="scene-report.")) / "results.json"
    summary = dict(cold_median_ms=round(float(np.median([s["process_s"] for s in cold]))*1000, 1),
                   warm_median_ms=round(float(np.median(warm))*1000, 1),
                   warm_max_ms=round(max(warm)*1000, 1),
                   warm_runs=len(warm))
    write(output, dict(summary=summary, partial_prone=prone, partial_supine=partial,
                       scenes={s[0].name: row for s, row in zip(samples, cold)}))
    print("PASS", summary, output)


if __name__ == "__main__":
    verify()
