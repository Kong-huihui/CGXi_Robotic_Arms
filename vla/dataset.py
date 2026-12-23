"""One folder per episode. Read state/action/image arrays without importing Isaac Sim."""
import json
from pathlib import Path

import numpy as np
import torch

from .policy import HORIZON, history, shrink, text_counts
from .tasks import tasks

BASE = Path(__file__).resolve().parent
DATA = BASE/"data"
RUN = BASE/"runs"/"tiny_vla"


def episode(i):
    return DATA/f"episode_{i:02d}"


def metadata(i):
    folder = episode(i)
    info = json.loads((folder/"episode.json").read_text())
    task = tasks()[i]
    assert info["success"] and info["episode"] == i
    assert info["instruction"] == task.instruction and info["split"] == task.split
    assert info["cameras"] == ["Overhead", "Left wrist", "Right wrist"]
    assert (info["fps"], info["steps"], info["physics_hz"],info["grip_percent"]) == (20,540,240,20)
    assert np.allclose(info["start"], task.start) and np.allclose(info["goal"],task.goal)
    assert np.allclose(info["meet"], task.meet)
    return info


def stack(ids, vocab, device):
    """No time, stage, path ID, contact force or simulator pose passed to the policy."""
    images, states, actions, text = [], [], [], []
    for i in ids:
        info = metadata(i)
        folder = episode(i)
        with np.load(folder/"signals.npz") as data:
            assert np.allclose(data["time_s"],np.arange(540)/20)
            state, action = data["state"], data["action"]
            assert state.shape == action.shape == (540,14)
            assert np.isfinite(state).all() and np.isfinite(action).all()
            states.append(state)
            actions.append(action)
        rgb = np.load(folder/"rgb.npy", mmap_mode="r")
        assert rgb.shape == (540,3,160,256,3) and rgb.dtype == np.uint8
        small = shrink(rgb)
        assert np.min(small.std(axis=(2,3,4))) > 3
        images.append(torch.from_numpy(small).to(device))
        text.append(text_counts(info["instruction"],vocab))

    def tensor(rows):
        return torch.from_numpy(np.stack(rows)).to(device)

    state = tensor(states)
    time = torch.arange(540,device=device)[:,None]+torch.arange(HORIZON,device=device)
    mask = (time<540)[None,:,:,None].expand(len(ids),-1,-1,-1)
    # Build the future window within each trajectory, and ignore its padded end.
    target = tensor(actions)[:,time.clamp_max(539)]-state[:,:,None,:]
    return (torch.cat(images), tensor(text).repeat_interleave(540,0),
            history(state).flatten(0,1), target.flatten(0,1), mask.flatten(0,1))
