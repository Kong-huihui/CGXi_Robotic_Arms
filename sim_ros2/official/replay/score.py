"""Check input parity and score 240 Hz sensed joint traces from the PICO experiment."""
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd
from scipy.spatial.transform import Rotation

from clearance import SCENE
from pico_guard import Guard
from sim_ros2.official.replay.conditioning import scaled
from sim_ros2.pico_right import RECORD

ROOT = Path('.isaacsim-local/official')
NEW = ROOT / 'manip'
OLD = ROOT / 'rmp_replay'
PROFILES = ('base', 'tuned', 'manip')


def folder(root, key):
    first = (root / (key + '.log')).read_text().splitlines()[0]
    return root / Path(first.removeprefix('TRACE ')).name


def load(root, key):
    sub = folder(root, key)
    record = json.loads((sub / 'result.json').read_text())
    goals = json.loads((sub / 'goals.json').read_text())
    stream = [json.loads(line) for line in next(sub.glob('?' * 32 + '.jsonl')).open()][72:]
    n = len(stream)
    assert (record['received'] == record['expected'] == n == len(goals)
            and not record['fault'] and record['gain'] == [100, 100]
            and record['variant'] == key.split('-')[1] and record['min_table_mm'] > 10.)
    frame = np.load(sub / 'render_deg.npy')
    q = np.vstack([np.load(sub / 'physical.npy'), frame[-1]])
    assert q.shape == (n*12 + 1, 6) and np.isfinite(q).all()
    np.testing.assert_allclose(q[::4], frame, rtol=0, atol=.0001)
    np.testing.assert_allclose(q[:-1:12], [x['feedback'][0]['q_deg'] for x in stream], atol=.0001)
    np.testing.assert_allclose(q[11::12], [x['actual'] for x in goals], atol=.0001)
    np.testing.assert_allclose([x['received_deg_m'][0][:6] for x in stream],
                               [x['cmd'] for x in goals], atol=.00001)
    assert all(x['pico']['modes'] == ['FOLLOW'] for x in stream)
    record['pads'] = [x['pico']['toy']['pads'] for x in stream]
    record['lifted'] = any(x['pico']['toy']['lifted'] for x in stream)
    target = np.array([r['target_mm'] + r['target_quat'] for r in goals])
    hand = [x['pico']['frame'] for x in stream]
    return record, q, target, hand, goals


def score(motion, key, trial):
    record, q, target, _, goals = trial
    # Independent world-frame FK using measured USD joints, not the solver prediction.
    poses = [motion.tool(0, x) for x in q[:-1]]
    tcp = np.array([p[0] for p in poses])
    errors = np.column_stack([
        np.linalg.norm(tcp[11::12]*1000 - target[:, :3], axis=1),
        np.degrees((Rotation.from_matrix([p[1].as_matrix() for p in poses[11::12]]) *
                    Rotation.from_quat(target[:, 3:]).inv()).magnitude())])
    np.testing.assert_allclose(errors, [[g['mm'], g['deg']] for g in goals], atol=.0001)
    frames = np.stack([p[2][:6] for p in poses]) @ motion.guard.pre[0, 1:7]
    axes = frames[:, :, :3, 2]
    linear = np.cross(axes, tcp[:, None, :] - frames[:, :, :3, 3])
    jac = np.concatenate((linear, axes), axis=2).transpose(0, 2, 1)
    sigma = np.linalg.svd(np.stack([scaled(j) for j in jac]), compute_uv=False)[:, -1]
    info = dict(key=key, source=record['clip'], count=len(goals),
                rms=np.sqrt(np.mean(errors**2, axis=0)).tolist(),
                p95=np.percentile(errors, 95, axis=0).tolist(),
                path=np.sum(abs(np.diff(q, axis=0)), axis=0).tolist(),
                peak=np.max(abs(q - q[0]), axis=0).tolist(),
                peak_400ms=np.max(abs(q[96:] - q[:-96]), axis=0).tolist(),
                j4_max=float(q[:, 3].max()), table_mm=record['min_table_mm'],
                pad_frames=sum(v > 0 for v in record['pads']), lifted=record['lifted'],
                low_samples=int((sigma < .010).sum()), sigma_min=float(sigma.min()))
    if key[0] == 'a':
        info['window_295_335'] = (q[67*12] - q[59*12]).tolist()
    print(key, len(goals), np.round([info['peak'][0], info['path'][0], *info['rms'],
                                     info['low_samples']/240, info['j4_max']], 3), flush=True)
    return info, errors


def main(clips):
    data = json.loads(RECORD.read_text())
    motion = Guard(Usd.Stage.Open(str(SCENE)), data, data['status']).motion
    errors = {k: [] for k in PROFILES}
    scores = {k: [] for k in PROFILES}
    durations = []
    for clip in clips:
        baseline = load(OLD, clip+'-base')
        for k in PROFILES:
            key = clip+'-'+k
            root = NEW if k == 'manip' else OLD
            trial = load(root, key)
            assert trial[0]['clip'] == baseline[0]['clip'] and trial[3] == baseline[3]
            assert trial[0]['pads'] == baseline[0]['pads'] and not trial[0]['lifted']
            np.testing.assert_allclose(trial[1][0], baseline[1][0], atol=.0001, rtol=0)
            np.testing.assert_allclose(trial[2], baseline[2], atol=.00001, rtol=0)
            if k == 'manip':
                durations.extend(g['solver_ms'] for g in trial[4])
            if k == 'tuned' and (NEW / (key+'.log')).exists() and (folder(NEW, key) / 'result.json').exists():
                rerun = load(NEW, key)
                np.testing.assert_allclose(rerun[1], trial[1], atol=.01, rtol=0)
                print(key, "repeat peak difference", abs(rerun[1]-trial[1]).max())
            info, err = score(motion, key, trial)
            errors[k].append(err)
            scores[k].append(info)
    totals = {}
    for k, group in scores.items():
        err = np.vstack(errors[k])
        totals[k] = dict(count=len(err), rms=np.sqrt((err**2).mean(axis=0)).tolist(),
                         p95=np.percentile(err, 95, axis=0).tolist(),
                         path=np.sum([s['path'] for s in group], axis=0).tolist(),
                         near_s=sum(s['low_samples'] for s in group)/240,
                         table_mm=min(s['table_mm'] for s in group))
        free = [i for i, trial in enumerate(group) if trial['pad_frames'] == 0]
        if free:
            noncontact = np.vstack([errors[k][i] for i in free])
            totals[k]['no_pad_clips'] = dict(count=len(noncontact),
                rms=np.sqrt((noncontact**2).mean(axis=0)).tolist(),
                j1_path=sum(group[i]['path'][0] for i in free))
        print(k, totals[k])
    print('plan time ms (median, p95, max)', np.percentile(durations, [50, 95, 100]))
    if clips == 'abcdefg':
        (NEW / 'scores.json').write_text(json.dumps(dict(groups=scores, totals=totals),
                                                    allow_nan=False, indent=2))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'abcdefg')
