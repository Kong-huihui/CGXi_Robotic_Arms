"""Export verified flat-pick demonstrations using the existing two-camera ACT schema."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

import cv2
import datasets
import numpy as np
import pyarrow.parquet as pq
from lerobot.datasets.compute_stats import get_feature_stats
from lerobot.datasets.lerobot_dataset import LeRobotDataset, LeRobotDatasetMetadata
from lerobot.datasets.utils import get_hf_features_from_features

from export import CAM, FEATURES, encode  # act_experiment/sticker_smol/export.py
from verify_flat import check, verify_episode

REPO = 'local/CGXi_soft_side_pick'


def pack(root, target, cases):
    meta = LeRobotDatasetMetadata.create(REPO, 20, FEATURES, root=target,
                                         robot_type='cgxi_c6_right_sim', use_videos=False)
    features = get_hf_features_from_features(meta.features)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for case in cases:
            i, n = case['id'], case['steps']
            src = root/f'episode_{i:03d}'
            checked = verify_episode(src, i)
            check(checked['session'] == case['session'] and checked['steps'] == n,
                  'Episode changed since verification')
            task = json.loads((src/'episode.json').read_text())['task']
            if i == 0:
                meta.add_task(task)
            check(meta.get_task_index(task) == 0, 'Task mismatch')
            idx = np.arange(n, dtype='int64')
            with np.load(src/'signals.npz') as s:
                data = {'timestamp': s['time_s'].astype('f'), 'frame_index': idx,
                        'episode_index': np.full_like(idx, i), 'index': idx + meta.total_frames,
                        'task_index': np.zeros_like(idx), 'observation.state': s['state'],
                        'action': s['action']}
            stats = {k: get_feature_stats(v, 0, v.ndim == 1) for k, v in data.items()}
            rgb = np.load(src/'rgb.npy', mmap_mode='r')
            for j, key in enumerate(CAM):
                view = rgb[:, j]
                sample = view[::8, ::2, ::2].astype('f') / 255.
                moments = get_feature_stats(sample, (0, 1, 2), False)
                stats[key] = {k: v if k == 'count' else v[:, None, None] for k, v in moments.items()}
                data[key] = list(pool.map(encode, view))
            out = target/meta.get_data_file_path(ep_index=i)
            out.parent.mkdir(parents=True, exist_ok=True)
            datasets.Dataset.from_dict(data, features=features, split='train').to_parquet(out)
            meta.save_episode(i, n, [task], stats)
            print('PACKED', i, n)


def verify_export(root, target, report):
    ds = LeRobotDataset(REPO, root=target, download_videos=False)
    check(len(ds) == report['steps'] and ds.num_episodes == 5 and ds.fps == 20, 'Counts')
    cursor = 0
    for case in report['cases']:
        i, n = case['id'], case['steps']
        src = root/f'episode_{i:03d}'
        item = ds[cursor]
        check(item['task'] == json.loads((src/'episode.json').read_text())['task'], 'Instruction')
        table = pq.read_table(target/ds.meta.get_data_file_path(i))
        np.testing.assert_array_equal(table['index'].to_numpy(), np.arange(cursor, cursor+n))
        with np.load(src/'signals.npz') as s:
            for key, raw in [('observation.state', 'state'), ('action', 'action'), ('timestamp', 'time_s')]:
                np.testing.assert_array_equal(np.array(table[key].to_pylist(), dtype='f'), s[raw].astype('f'))
        rgb = np.load(src/'rgb.npy', mmap_mode='r')
        for j, key in enumerate(CAM):
            decoded = item[key].permute(1, 2, 0).numpy()
            np.testing.assert_array_equal((decoded*255).round().astype('uint8'), rgb[0, j])
            for t, blob in enumerate(table[key]):
                img = cv2.imdecode(np.frombuffer(blob.as_py()['bytes'], np.uint8), cv2.IMREAD_COLOR)
                np.testing.assert_array_equal(img[:, :, ::-1], rgb[t, j])
        cursor += n
    print('LEROBOT_VERIFIED', ds.num_episodes, len(ds), 'images', len(ds)*len(CAM))


if __name__ == '__main__':
    cv2.setNumThreads(1)
    datasets.disable_progress_bars()
    root = Path(sys.argv[1]).resolve(strict=True)
    check(root.parent == Path(__file__).resolve().parent/'data', 'Expected sim_ros2/data batch')
    report = json.loads((root/'verified.json').read_text())
    check([c['id'] for c in report['cases']] == list(range(5)), 'Expected five cases')
    target = root/'lerobot'
    if target.exists():
        verify_export(root, target, report)
    else:
        tmp = root/'.packing'
        pack(root, tmp, report['cases'])
        verify_export(root, tmp, report)
        tmp.rename(target)
