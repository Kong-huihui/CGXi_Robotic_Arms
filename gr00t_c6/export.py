"""Export the 100 simulator episodes for GR00T, without touching the original dataset."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent
SRC = ROOT.parent / "act_experiment/sticker_smol"
ORIG = SRC / "run/CGXi_right_plush_100"
VIEWS = ["overhead", "right_wrist"]
GROUPS = {"single_arm": {"start": 0, "end": 6}, "gripper": {"start": 6, "end": 7}}
MODALITY = {
    "state": GROUPS, "action": GROUPS,
    "video": {key: {"original_key": "observation.images." + key} for key in VIEWS},
    "annotation": {"human.task_description": {"original_key": "task_index"}},
}
FPS, N = 20, 301


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def encode(path, frames):
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), "w", format="mp4") as container:
        stream = container.add_stream("libx264", rate=FPS, options={"crf": "16", "preset": "fast"})
        stream.width, stream.height, stream.pix_fmt, stream.thread_count = 256, 160, "yuv420p", 2
        for frame in frames:
            container.mux(stream.encode(av.VideoFrame.from_ndarray(frame, format="rgb24")))
        container.mux(stream.encode())
    with av.open(str(path)) as container:
        container.streams.video[0].thread_count = 2
        times, error = [], []
        for i, frame in enumerate(container.decode(video=0)):
            times.append(frame.time)
            error.append(np.abs(frame.to_ndarray(format="rgb24").astype("i2") - frames[i]).mean())
        np.testing.assert_allclose(times, np.arange(N) / FPS, atol=1e-6)
        if np.mean(error) > 6:
            raise ValueError(f"Check image fidelity in {path}")
        return float(np.mean(error))


def export_split(out, split, ids):
    base = out / split
    meta = base / "meta"
    meta.mkdir(parents=True)
    tasks = (ORIG / "meta/tasks.jsonl").read_text()
    (meta / "tasks.jsonl").write_text(tasks)
    task_id = {t["task"]: t["task_index"] for t in map(json.loads, tasks.splitlines())}
    info = json.loads((ORIG / "meta/info.json").read_text())
    info.update(total_episodes=len(ids), total_frames=N*len(ids), total_videos=2*len(ids),
                splits={split: f"0:{len(ids)}"},
                video_path="videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4")
    for v in MODALITY["video"].values():
        info["features"][v["original_key"]]["dtype"] = "video"
    write_json(meta / "info.json", info)
    write_json(meta / "modality.json", MODALITY)
    write_json(meta / "source_ids.json", ids)

    def convert(item):
        j, i = item
        src = SRC / f"data/episode_{i:03d}"
        ep = json.loads((src / "episode.json").read_text())
        if not (ep["success"] and ep["id"] == i and ep["split"] == split and ep["arm"] == "right"
                and ep["steps"] == N and ep["fps"] == FPS and ep["views"] == ["Overhead", "Right wrist"]):
            raise ValueError(src)
        idx = np.arange(N, dtype="int64")
        with np.load(src / "signals.npz") as z:
            np.testing.assert_allclose(z["time_s"], idx/FPS, atol=1e-6)
            rows = {"timestamp": z["time_s"].astype("f4"), "frame_index": idx, "index": j*N + idx,
                    "episode_index": np.full_like(idx, j), "task_index": np.full_like(idx, task_id[ep["task"]])}
            for name, col in [("state", "observation.state"), ("action", "action")]:
                a = z[name]
                if a.shape != (N, 7) or a.dtype != np.float32 or not np.isfinite(a).all():
                    raise ValueError(f"{src} {name}")
                rows[col] = pa.FixedSizeListArray.from_arrays(a.ravel(), 7)
        path = base / info["data_path"].format(episode_chunk=0, episode_index=j)
        path.parent.mkdir(parents=True, exist_ok=True)
        table = pa.table(rows)
        pq.write_table(table, path)
        if not pq.read_table(path).equals(table):
            raise ValueError(path)
        rgb = np.load(src / "rgb.npy", mmap_mode="r")
        if rgb.shape != (N, 2, 160, 256, 3) or rgb.dtype != np.uint8:
            raise ValueError(src)
        errors = []
        for camera, v in enumerate(MODALITY["video"].values()):
            video = info["video_path"].format(episode_chunk=0, episode_index=j, video_key=v["original_key"])
            errors.append(encode(base / video, rgb[:, camera]))
        return {"episode_index": j, "tasks": [ep["task"]], "length": N}, errors

    with ThreadPoolExecutor(3) as pool, (meta / "episodes.jsonl").open("w") as f:
        metrics = []
        for episode, errors in pool.map(convert, enumerate(ids)):
            f.write(json.dumps(episode) + "\n")
            metrics.append(errors)
    print(split, len(ids), "episodes,", N*len(ids), "steps, mean RGB MAE", np.mean(metrics, axis=0))


if __name__ == "__main__":
    ids = json.loads((ORIG / "split_ids.json").read_text())
    if sorted(ids["train"] + ids["validation"]) != list(range(100)) or len(ids["train"]) != 90:
        raise ValueError("Unexpected split")
    dest = ROOT / "data"
    if dest.exists():
        raise FileExistsError(dest)
    with TemporaryDirectory(dir=ROOT, prefix=".build-") as d:
        for key in ("train", "validation"):
            export_split(Path(d), key, ids[key])
        Path(d).rename(dest)
