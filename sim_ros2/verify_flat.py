"""Cross-check a five-start simulated pick batch against controller logs and plans."""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np

OFFSETS = [(0, 0), (-10, 0), (10, 0), (0, -10), (0, 10)]


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify_episode(folder, case):
    m = json.loads((folder/'episode.json').read_text())
    plan = json.loads((folder/'flat-path.json').read_text())
    session = m['session']
    rows = [json.loads(line) for line in (folder/(session+'.jsonl')).read_text().splitlines()]
    n = m['steps']
    check(m['id'] == case and tuple(m['offset_mm']) == OFFSETS[case] and m['success']
          and m['simulation_only'] and plan['simulation_only'] and plan['session'] == session
          and m['arm'] == plan['arm'] == 'right' and m['views'] == ['Overhead', 'Right wrist']
          and m['side_view'] == 'Gripper side', 'Wrong case, source or cameras')
    check(n == len(rows) == m['points'] == len(plan['points']) == 584
          and m['fps'] == plan['control_hz'] == 20 and m['seconds'] == n/20
          and (m['physics_hz'], m['render_hz']) == (240, 60)
          and m['physics_steps'] == 12*n and m['frames'] == 3*n, 'Wrong length or cadence')
    rgb = np.load(folder/'rgb.npy', mmap_mode='r')
    side = np.load(folder/'side_rgb.npy', mmap_mode='r')
    wrist = np.load(folder/'wrist_rgb.npy', mmap_mode='r')
    native_n = n*30//20
    check(wrist.shape == (native_n, 240, 424, 3) and wrist.dtype == np.uint8
          and m['wrist_frames'] == native_n and m['wrist_rgb']['fps'] == 30
          and m['wrist_rgb']['size_wh'] == [424, 240]
          and m['wrist_rgb']['model'] == 'inverse_brown_conrady', 'D455 profile')
    check(rgb.shape == (n, 2, 160, 256, 3) and side.shape == (n, 160, 256, 3)
          and rgb.dtype == side.dtype == np.uint8, 'RGB layout')
    repeats = []
    for view in [rgb[:, 0], rgb[:, 1], side, wrist]:
        check(np.ptp(view, axis=(1, 2, 3)).min() >= 16
              and np.abs(np.diff(view[::20].astype('f'), axis=0)).mean(axis=(1, 2, 3)).max() > 1,
              'Empty or static view')
        repeats.append(int(np.all(view[1:] == view[:-1], axis=(1, 2, 3)).sum()))
    with np.load(folder/'signals.npz') as f:
        s = dict(f)
    for k, v in s.items():
        if v.dtype.kind == 'f':
            check(np.isfinite(v).all(), k)
    t = np.arange(n)/20
    np.testing.assert_allclose(s['time_s'], t)
    np.testing.assert_allclose(s['wrist_time_s'], np.arange(native_n)/30)
    np.testing.assert_allclose(s['wrist_time_s'][::3], t[::2])
    np.testing.assert_allclose(s['issue_s'], t+.05)
    np.testing.assert_array_equal(s['contact_valid'], t > 0)
    points = plan['points']
    check(np.all(s['phase'][:20] == 'settle') and np.all(s['phase'][20:140] == 'approach'),
          'Missing one-second park or six-second approach')
    np.testing.assert_allclose(m['park_tip_mm'], [325, -390, 865], atol=.3)
    check(0 <= m['park_tilt_deg'] <= .25, 'Gripper is not pointing down at rest')
    for point in points[:20]:
        np.testing.assert_allclose(point['tip_world_mm'], [325, -390, 865], atol=.01)
    for i, (r, p) in enumerate(zip(rows, points)):
        check(r['tick'] == i and r['feedback'][0]['index'] == i and r['session'] == session
              and r['physics_step'] == (i+1)*12 and p['issue_ms'] == (i+1)*50
              and r['pico']['phase'] == s['phase'][i] == p['phase'], f'Desync at {i}')
    latency = max(r['read_ms']+r['goal_ms'] for r in rows)
    check(latency < 50, 'ROS transaction overrun')
    feedback = [r['feedback'][0] for r in rows]
    state = np.array([[*r['q_deg'], r['gap_mm']] for r in feedback], dtype='f')
    action = np.array([r['received_deg_m'][0] for r in rows])
    action[:, 6] *= 1000
    np.testing.assert_allclose(action, [[*p['joints_deg'], p['gap_mm']] for p in points], atol=1e-8, rtol=0)
    np.testing.assert_array_equal(s['state'], state)
    np.testing.assert_array_equal(s['action'], action.astype('f'))
    cameras = s['camera_to_world']
    check(cameras.shape == (n, 3, 4, 4) and np.ptp(cameras[:, 0], axis=0).max() < 1e-6
          and np.ptp(cameras[:, 1:, 0, 3], axis=0).min() > .2, 'Camera transforms')
    np.testing.assert_allclose(np.linalg.norm(s['pose'][:, 3:], axis=1), 1, atol=1e-5)
    start = np.array([100, -390, 847]) + [*OFFSETS[case], 0]
    target = start + [300, 0, 0]
    np.testing.assert_allclose(m['start_mm'], start)
    np.testing.assert_allclose(m['target_mm'], target)
    np.testing.assert_allclose(s['pose'][0, :3]*1000, start, atol=.2)
    error = float(np.linalg.norm(s['final'][:3].astype(float)*1000 - target))
    np.testing.assert_allclose(error, m['placement_error_mm'], atol=.001)
    carry = s['phase'] == 'carry'
    held = np.isin(s['phase'], ['lift', 'carry', 'lower'])
    check(carry.sum() == 120 and s['touch'][held].all() and not s['table_touch'][carry].any()
          and s['table_touch'][-10:].all() and not s['touch'][-10:].any()
          and not m['final']['contacts'] and m['final']['table'] and error < 5
          and m['lift_mm'] > 90 and abs(m['start_roll_deg'] - 12) < .1
          and m['min_table_mm'] > 10 and s['clearance_mm'].min() > 10, 'Motion or contact check')
    return dict(id=case, session=session, offset_mm=m['offset_mm'], steps=n, peak_ros_ms=latency,
                repeated_adjacent_rgb=repeats,
                placement_error_mm=error, lift_mm=m['lift_mm'], min_table_mm=m['min_table_mm'],
                deformation=m['deformation'])


def preview(root):
    rgb = np.load(root/'episode_000/rgb.npy', mmap_mode='r')
    side = np.load(root/'episode_000/side_rgb.npy', mmap_mode='r')
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
           '-s', '768x160', '-r', '20', '-i', 'pipe:0', '-c:v', 'libx264', '-crf', '16',
           '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(root/'preview.mp4')]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for views, extra in zip(rgb, side):
            proc.stdin.write(np.concatenate([*views, extra], axis=1).tobytes())
        proc.stdin.close()
        check(proc.wait() == 0, 'ffmpeg failed')


def write_summary(root, report):
    lines = [
        '# 微侧躺玩偶抓放 · Isaac Sim 右臂示范', '',
        f"{report['episodes']} 条轨迹，{report['steps']:,} 组观测与动作，"
        f"{report['seconds']} 秒仿真时间。初始侧倾 12°，抬升约 100 mm，右移 300 mm。",
        '',
        '[采集和字段说明](../../README.md#采集微侧躺抓放数据) · [校验结果](verified.json)',
        '',
        '| 轨迹 | 起点偏移 XY (mm) | 抬升 (mm) | 最小桌面净距下界 (mm) | 落点误差 (mm) | 搬运时头部平均压缩 (mm) |',
        '| --- | --- | --- | --- | --- | --- |',
    ]
    if (root/'preview.mp4').exists():
        lines[4] += ' · [原位三视角视频](preview.mp4)'
    for c in report['cases']:
        name = f"episode_{c['id']:03d}"
        lines.append(f"| [{name}]({name}/episode.json) | {tuple(c['offset_mm'])} | "
                     f"{c['lift_mm']:.2f} | {c['min_table_mm']:.2f} | {c['placement_error_mm']:.2f} | "
                     f"{c['deformation']['head_carry_mean_mm']:.2f} |")
    lines += ['', '原始数据包含顶视、右腕和跟随夹爪的侧视。LeRobot 导出只使用顶视和右腕。'
              '这些数据来自规划器示范，未连接真机，不能据此评估学习策略的成功率。', '']
    (root/'README.md').write_text('\n'.join(lines))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', type=Path)
    parser.add_argument('--preview', action='store_true')
    args = parser.parse_args()
    root = args.batch.resolve(strict=True)
    check(root.parent == Path(__file__).resolve().parent/'data', 'Expected sim_ros2/data batch')
    cases = [verify_episode(root/f'episode_{i:03d}', i) for i in range(len(OFFSETS))]
    check(len({e['session'] for e in cases}) == len(cases), 'Duplicate session')
    total = sum(e['steps'] for e in cases)
    report = dict(simulation_only=True, episodes=len(cases), steps=total, seconds=total/20,
                  images=3*total, fps=20, wrist_native_images=total*30//20, wrist_native_fps=30,
                  min_table_mm=min(e['min_table_mm'] for e in cases),
                  max_placement_error_mm=max(e['placement_error_mm'] for e in cases),
                  mean_placement_error_mm=float(np.mean([e['placement_error_mm'] for e in cases])),
                  cases=cases)
    if args.preview:
        preview(root)
    (root/'verified.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    write_summary(root, report)
    print('VERIFIED', {k:v for k,v in report.items() if k != 'cases'})
