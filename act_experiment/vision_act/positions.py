"""New starts in millimetres. The goal, instructions and grasp types do not change."""
from dataclasses import replace
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from vla.tasks import tasks

# Four outer upright starts and eight edge/corner placements for the left-side grasp.
TRAIN = {
    26: (-193, -298, False), 27: (-191, -244, False),
    28: (-105, -300, False), 29: (-107, -246, False),
    30: (-179, -292, True), 31: (-178, -251, True),
    32: (-119, -293, True), 33: (-118, -252, True),
    34: (-150, -294, True), 35: (-146, -250, True),
    36: (-180, -270, True), 37: (-117, -274, True),
}
TEST = {
    38: (-187, -276, False), 39: (-142, -248, False),
    40: (-170, -286, True), 41: (-127, -258, True),
}
assert len({p[:2] for p in [*TRAIN.values(),*TEST.values()]}) == len(TRAIN)+len(TEST)

def task_for(i):
    x, y, side = (TRAIN | TEST)[i]
    a, b = (x+149)/30., (y+272)/18.
    # Preserve the demonstration generator's smooth variation in meeting point and arc.
    return replace(tasks()[0], episode=i, start=(x/1000,y/1000),
                   split="train" if i in TRAIN else "test",
                   meet=(.010*a-.003*b, -.272+.006*b, .133+.006*a+.005*b),
                   arc=.007*a-.004*b), side


def load_extra(root, i):
    """Reject incomplete, mislabeled or failed data before batching any new example."""
    import json
    import numpy as np
    from episodes import summarize

    assert i in TRAIN
    task, side = task_for(i)
    folder = root / "data" / f"episode_{i:02d}"
    meta = json.loads((folder / "episode.json").read_text())
    n = 680 if side else 540
    assert meta["episode"] == i and meta["split"] == "train" and meta["side"] == side
    assert meta["steps"] == n and meta["success"] and meta["instruction"] == task.instruction
    assert meta["goal"] == list(task.goal) and meta["start"] == list(task.start)
    assert (meta["fps"],meta["physics_hz"],meta["grip_percent"]) == (20,240,20)
    assert meta["cameras"] == ["Overhead","Left wrist","Right wrist"]
    with np.load(folder / "signals.npz") as s:
        x,y = s["state"],s["action"]
        assert x.shape == y.shape == (n,14)
        assert np.isfinite(x).all() and np.isfinite(y).all()
        score = summarize(task if side else replace(task,episode=0),
                          s["pose"],s["touch"],s["final"],s["final_gap"])
        score["episode"] = i
        assert all(meta[key] == val for key,val in score.items())
        assert np.allclose(s["time_s"],np.arange(n)/20)
    frames = np.load(folder / "rgb.npy",mmap_mode="r")
    assert frames.shape == (n,3,160,256,3) and frames.dtype == np.uint8
    for camera in frames[::30].transpose(1,0,2,3,4):
        assert np.max(np.abs(np.diff(camera.astype(float),axis=0)).mean((1,2,3))) > 1
    return meta,frames,x,y


def augment_dataset(raw, source, root):
    import torch
    from learn import act
    images,x,y,ends,records = raw
    n = len(x)
    blocks = [[images],[x],[y],[ends]]
    for i in TRAIN:
        meta,frames,state,action = load_extra(root,i)
        n += len(state)
        records.append(meta)
        for bank,arr in zip(blocks,(act.resize(frames),state,action)):
            bank.append(torch.from_numpy(arr).to(x.device))
        blocks[3].append(torch.full((len(state),), n, device=x.device, dtype=ends.dtype))
    train_xy = {tuple(m["start"]) for m in records}
    test_xy = {task_for(i)[0].start for i in TEST} | {t.start for t in tasks()[16:]} | {(-.148,-.272)}
    assert len(test_xy) == 9 and test_xy.isdisjoint(train_xy)
    assert len(train_xy) == len(records) and len({m["instruction"] for m in records}) == 1
    assert [m["episode"] for m in records] == [*source.TRAIN, *TRAIN]
    return (*[torch.cat(tensors) for tensors in blocks], records)
