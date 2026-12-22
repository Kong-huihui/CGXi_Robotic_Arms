"""Kinematic screening with ideal feedback. Never load a controller or send commands."""
import argparse
import json
from pathlib import Path

import numpy as np
from pxr import Usd

from clearance import SCENE
from g6_clearance import ClearanceError
from pico_guard import Guard
from pico_settings import Settings
from sim_ros2.pico_right import RECORD, AXIS_CENTER
from sim_ros2.official.evaluation import Trial, SOLVERS, excerpt


def recorded_targets(folder, g):
    session = json.loads((folder/'session.json').read_text())
    axes = session.get('table_axes_deg')
    g.settings = Settings(round(session['hand_gain']*100), round(session['rotation_gain']*100),
                          session['planning_hz'], axes is not None, *(axes or [0.,0.]))
    if g.settings.hz != 20:
        raise ValueError('Expected a 20 Hz single-grip recording')
    hands = [json.loads(l) for l in (folder/'buttons.jsonl').read_text().splitlines()]
    i = 0
    targets = []
    origin = None
    for row in map(json.loads, (folder/'trace.jsonl').read_text().splitlines()):
        if row['kind'] != 'start' and row.get('arm_sent') is None:
            continue
        if row['kind'] == 'start':
            if origin is not None:
                raise ValueError('Use a single-grip recording')
            origin = np.array([*row['q_deg'], row['actual_mm']/1000])
            g.actual[0] = origin
        stamp = row['arm_input_ns'] or row['input'][0]
        first = i
        while i < len(hands) and hands[i][0] <= stamp:
            i += 1
        if origin is None or not i or hands[i-1][0] != stamp:
            raise ValueError('Missing command-time controller sample')
        g.controls.feed(hands[first:i], stamp, row['actual_mm'], False, cycle_input=True)
        if g.controls.released:
            raise ValueError('Clutch released during excerpt')
        targets.append(g.hand_target())
    if not targets:
        raise ValueError('No grip found')
    return origin, targets


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--recording', type=Path)
    parser.add_argument('--solver', choices=SOLVERS)
    args = parser.parse_args()
    data = json.loads(RECORD.read_text())
    stage = Usd.Stage.Open(str(SCENE))
    g = Guard(stage, data, data['status'])
    if args.recording:
        folder = args.recording.resolve(strict=True)
        if not folder.is_relative_to(Path.cwd()):
            raise ValueError('Project recording only')
        start, targets = recorded_targets(folder, g)
    else:
        start = np.r_[AXIS_CENTER, .00005]
        targets = excerpt(g.motion, start[:6])
    g.models[0].segment(start[None], start[None], 'comparison start')
    results = dict(source=str(args.recording or 'ik_sample.json'), targets=len(targets),
                   initial=start.tolist(), feedback='ideal previous command', solvers={})
    for name in ((args.solver,) if args.solver else SOLVERS):
        trial = Trial(name, g.motion, args.output)
        point = start.copy()
        blocked = None
        try:
            for k, target in enumerate(targets):
                q = trial.step(point[:6], point[:6], target)
                next_point = np.r_[q, start[6]]
                g.models[0].segment(point[None], next_point[None], 'offline sweep')
                point = next_point
        except (ClearanceError, ValueError) as e:
            blocked = dict(index=k, reason=str(e))
            del trial.samples[k:]
        finally:
            trial.close()
        entry = dict(**trial.metrics(), blocked=blocked)
        results['solvers'][name] = entry
        print(name, entry, flush=True)
        (args.output/(name+'.json')).write_text(json.dumps(trial.samples, allow_nan=False))
    (args.output/'scores.json').write_text(json.dumps(results, indent=2, allow_nan=False))
    if any(r['blocked'] for r in results['solvers'].values()):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
