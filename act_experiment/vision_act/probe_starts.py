"""Inspect first-observation predictions on training scenes only. This does not run the robot."""

import numpy as np
import torch

from train import act, source, OUT, ROOT
from positions import TRAIN

@torch.no_grad()
def main():
    ids, frames, state, reference = [], [], [], []
    for i in [*source.TRAIN, *TRAIN]:
        folder = source.folder(i) if i in source.TRAIN else ROOT/"data"/f"episode_{i:02d}"
        if not (folder / "episode.json").exists():
            continue
        ids.append(i)
        images = np.load(folder/"rgb.npy",mmap_mode="r")
        frames.append(images[0].copy())
        with np.load(folder/"signals.npz") as s:
            state.append(s["state"][0])
            reference.append(s["action"][39,[0,5]])
    model = act.load(OUT)
    x = torch.from_numpy(act.resize(np.stack(frames))).to(act.DEVICE)
    y = torch.from_numpy(np.stack(state)).to(act.DEVICE)
    predictions = []
    for gain in [.985,1.,1.015]:
        obs = act.observation(x,y)
        for name in act.KEYS:
            obs[name].mul_(gain).clamp_(0,1)
        predictions.append(model.predict_action_chunk(obs)[:,39,[0,5]].cpu().numpy())
    print("Demonstration starts | left joints J1 and J6 at +2s | reference and predictions at -1.5%, nominal and +1.5% brightness")
    for j,i in enumerate(ids):
        print(i, np.round(reference[j],1), *(np.round(pred[j],1) for pred in predictions))
    act.write(OUT / "initial_actions.json",dict(ids=ids, target=np.stack(reference).tolist(), gain=[.985,1.,1.015], prediction=np.stack(predictions).tolist()))

if __name__ == "__main__":
    main()
