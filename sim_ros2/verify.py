"""Offline check of the DDS messages actually consumed in a SmolVLA session."""
import json
from pathlib import Path
import sys
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SMOL = ROOT / 'act_experiment/sticker_smol'
sys.path.insert(0, str(SMOL))
import sim_results


def check(folder):
    score = json.loads((folder/'score.json').read_text())
    assert score['transport'] == 'rclpy Humble'
    assert not score['blocked'] and score['steps'] == 360
    assert score['control_hz'] == 20 and score['physics_hz'] == 240
    assert score['render_hz'] == 60 and score['physics_steps'] == 4320
    assert score['period'] == 10 and score['horizon'] == 50 and score['queries'] == 36
    assert score['trace'] == score['session']+'.jsonl'
    trace = [json.loads(t) for t in (folder.parent/score['trace']).read_text().splitlines()]
    assert len(trace) == score['steps']
    durations = []
    feedback = []
    stamp = -1
    for i, item in enumerate(trace):
        assert item['session'] == score['session'] and item['tick'] == i
        assert item['physics_step'] == (i+1)*12
        assert item['stamp_ns'] > stamp
        for arm in item['feedback']:
            assert arm['index'] == i
            sec, ns = arm['stamp']
            assert stamp < sec*10**9+ns <= item['stamp_ns']
        stamp = item['stamp_ns']
        assert np.all(np.array(item['min_clearance_mm']) > [10, 20])
        durations.append(item['read_ms']+item['goal_ms'])
        feedback.append([[*arm['q_deg'], arm['gap_mm']] for arm in item['feedback']])
    assert np.isfinite(durations).all() and max(durations) < 50
    with np.load(folder/'rollout.npz') as z:
        decoded = np.array([item['received_deg_m'] for item in trace])
        np.testing.assert_array_equal(decoded, z['buffered'])
        np.testing.assert_array_equal(np.reshape(feedback, (360,14)), z['state'])
        np.testing.assert_allclose(decoded[:,1,6], z['target'][:,6].astype(float).clip(.05,145)/1000,
                                   atol=1e-10, rtol=0)
        assert np.max(abs(np.diff(decoded[:,:,:6], axis=0))) <= 38/20+1e-9
    audited = sim_results.audit(folder)
    return dict(episode=score['id'], session=score['session'], weights=score['weights'],
                points=len(trace), feedback_groups=len(feedback), physics_steps=score['physics_steps'],
                min_clearance_mm=score['min_clearance_mm'], placed=audited['placed'],
                strict=audited['success'], lift_mm=score['lift_mm'], error_mm=score['center_error_mm'],
                blocked=score['blocked'], transport_ms=dict(zip(('median','p95','max'),
                np.percentile(durations,[50,95,100]).round(3).tolist())))


def main():
    if not __debug__:
        raise RuntimeError('Verification requires enabled assertions')
    base = (ROOT/'.isaacsim-local/ros2').resolve()
    folder = Path(sys.argv[1]).resolve()
    assert folder.parent == base and folder.name.startswith('vla-rollout.')
    cfg = json.loads((SMOL/'run/recovery/mixed/summary.json').read_text())
    sim_results.CFG = dict(cfg, best_sha256=cfg['selected_sha256'])
    cases = sorted(folder.glob('episode_*'))
    assert cases and len(cases) == len(list(folder.glob('*.jsonl')))
    result = [check(p) for p in cases]
    for p in cases:
        sim_results.video(p)
    text = json.dumps(result, indent=2, allow_nan=False)
    (folder/'verified.json').write_text(text+'\n')
    print(text)


if __name__ == '__main__':
    main()
