"""Run with the NVIDIA N1.7 environment. No robot interface or training."""
import json
from pathlib import Path
import shutil

import numpy as np
from gr00t.data.dataset.lerobot_episode_loader import LeRobotEpisodeLoader
from gr00t.data.dataset.sharded_single_step_dataset import extract_step_data
from gr00t.data.stats import generate_stats, generate_rel_stats
from c6_config import c6_config, EmbodimentTag

data = Path(__file__).resolve().parent / "data"
train, val = data / "train", data / "validation"
tag = EmbodimentTag.NEW_EMBODIMENT
ids = [json.loads((root / "meta/source_ids.json").read_text()) for root in (train, val)]
assert sorted(ids[0] + ids[1]) == list(range(100))
assert ids[1] == [20, 21, 22, 23, 24, 75, 76, 77, 78, 79]
generate_stats(train)
generate_rel_stats(train, tag)
for filename in ("stats.json", "relative_stats.json"):
    shutil.copyfile(train / "meta" / filename, val / "meta" / filename)

for dataset, expected in ((train, 90), (val, 10)):
    loader = LeRobotEpisodeLoader(dataset, c6_config)
    assert len(loader) == expected
    episodes = [json.loads(s) for s in (dataset / "meta/episodes.jsonl").read_text().splitlines()]
    for index in range(len(loader)):
        df = loader[index]
        assert len(df) == 301
        for camera in ("overhead", "right_wrist"):
            frames = np.stack(df[f"video.{camera}"])
            assert frames.shape == (301, 160, 256, 3) and frames.dtype == np.uint8
            del frames
        for t in (0, 95, 285):
            step = extract_step_data(df, t, c6_config, tag)
            assert step.text == episodes[index]["tasks"][0]
            for key, dim in (("single_arm", 6), ("gripper", 1)):
                assert step.states[key].shape == (1, dim)
                assert step.actions[key].shape == (16, dim)
                np.testing.assert_array_equal(step.actions[key], np.stack(df[f"action.{key}"].iloc[t:t+16]))
    print(dataset.name, len(loader), "episodes checked")
