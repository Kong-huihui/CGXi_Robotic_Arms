"""A single-task reference: regress the whole trajectory from the initial overhead image.

The first 0.3 s contain no movement. No pose, path ID, target, IK, future image
or validation action is available to the regressor at inference.
"""
from pathlib import Path
import numpy as np

from .tasks import tasks

BASE = Path(__file__).resolve().parent
MODEL = BASE/"runs"/"visual_baseline.npz"


def features(overhead):
    rgb = np.asarray(overhead, dtype=np.float64).mean(axis=0)
    y,x = np.indices(rgb.shape[:2])
    weight = np.clip(np.minimum(rgb[:,:,0],rgb[:,:,1])-rgb[:,:,2]-30,0,180)
    if weight.sum() < 1000:
        raise ValueError("Yellow toy is not visible in the initial overhead frames")
    # A quadratic fit captures some curvature in the arm's joint-space trajectory.
    u,v = (np.array([(x*weight).sum(),(y*weight).sum()])/weight.sum()-[108.,96.])/4.
    return np.array([1.,u,v,u*v,u*u,v*v])


def observation(i):
    images = np.load(BASE/"data"/f"episode_{i:02d}"/"rgb.npy",mmap_mode="r")
    return features(images[:6,0])


def fit():
    ids = [t.episode for t in tasks() if t.split=="train"]
    design = np.stack([observation(i) for i in ids])
    targets = []
    for i in ids:
        with np.load(BASE/"data"/f"episode_{i:02d}"/"signals.npz") as z:
            targets.append(z["action"].flatten())
    weights,_,rank,_ = np.linalg.lstsq(design,np.stack(targets),rcond=None)
    assert rank == design.shape[1]
    MODEL.parent.mkdir(exist_ok=True)
    np.savez_compressed(MODEL,weights=weights,ids=ids)
    print("Fitted visual trajectory baseline",weights.shape,ids)


def predict(i):
    with np.load(MODEL) as model:
        if i in model["ids"]:
            raise ValueError("Test this baseline on held-out starts only")
        return (observation(i)@model["weights"]).reshape(540,14)


if __name__=="__main__":
    fit()
