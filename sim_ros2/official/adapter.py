"""Bridge measured G6/C6 frames to offline planners. No cabinet API."""
import json
from pathlib import Path
import select
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import numpy as np
from scipy.spatial.transform import Rotation

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]/'ROS2-humble-v1.3b/v1.3b/cgx_ros/src'
CONFIG = SRC/'robot_moveit_config/config'
NAMES = [f'G6_joint{i}' for i in range(1, 7)]
TIP = 'cgxi_fingertip'
PERIOD = .05


def pose(p, r):
    t = np.eye(4)
    t[:3, :3] = r.as_matrix()
    t[:3, 3] = p
    return t


def origin(node, t):
    node.set('xyz', ' '.join(map(str, t[:3, 3])))
    node.set('rpy', ' '.join(map(str, Rotation.from_matrix(t[:3, :3]).as_euler('xyz'))))


def model_data(motion, low, high, rates):
    """Preserve the manufacturer's chain, with measured DH and a fixed tool tip."""
    urdf = ET.parse(SRC/'my_robot_description/urdf/G6.urdf').getroot()
    srdf = ET.parse(CONFIG/'multipleshapes.srdf').getroot()
    group = srdf.find('group')
    chain = group.find('chain')
    if (chain.get('base_link'), chain.get('tip_link')) != ('G6_base', 'G6_link6'):
        raise ValueError('Unexpected CGXi SRDF')
    if [j.get('name') for j in urdf.findall('joint')] != NAMES:
        raise ValueError('Unexpected CGXi joint order')
    # Transform of joint i relative to its parent joint frame.
    pre, post = motion.guard.pre[0], motion.guard.post[0]
    for i, joint in enumerate(urdf.findall('joint'), 1):
        if joint.get('type') != 'revolute' or joint.find('axis').get('xyz') != '0 0 1':
            raise ValueError('Expected revolute local Z')
        origin(joint.find('origin'), post[i-1] @ pre[i])
        limit = joint.find('limit')
        for key, val, tighter in [('lower', low[i-1], max), ('upper', high[i-1], min),
                                  ('velocity', rates[i-1], min)]:
            limit.set(key, str(tighter(float(limit.get(key)), float(np.deg2rad(val)))))
    ET.SubElement(urdf, 'link', name=TIP)
    tool = ET.SubElement(urdf, 'joint', name='fixed_ag105_tip', type='fixed')
    ET.SubElement(tool, 'parent', link='G6_link6')
    ET.SubElement(tool, 'child', link=TIP)
    t = post[6] @ pre[7] @ post[7]
    t[:3, 3] = (t @ motion.pivot_offset)[:3]
    origin(ET.SubElement(tool, 'origin'), t)
    chain.set('tip_link', TIP)
    # MoveIt uses the vendor collision meshes. Isaac checks the full workcell.
    for link in urdf.findall('link'):
        for visual in link.findall('visual'):
            link.remove(visual)
    for mesh in urdf.iter('mesh'):
        mesh.set('filename', mesh.get('filename').replace('package://', 'file:///vendor/'))
    description = ET.tostring(urdf, encoding='unicode')
    for link in urdf.findall('link'):
        for collision in link.findall('collision'):
            link.remove(collision)
    return dict(urdf=description, kinematic_urdf=ET.tostring(urdf, encoding='unicode'),
                srdf=ET.tostring(srdf, encoding='unicode'), group=group.get('name'),
                base=chain.get('base_link'), tip=TIP, names=NAMES, period=PERIOD)


class Planner:
    """One request per simulated control cycle. Failed workers are never restarted."""
    def __init__(self, name, motion, low, high, rates, log, *, simulation=True, combined=False):
        if combined and name != 'rmpflow':
            raise ValueError('Joint tuning requires RMPflow')
        self.motion, self.low, self.high = motion, low, high
        self.step = np.array(rates)*PERIOD
        self.world_to_base = np.linalg.inv(motion.guard.pre[0, 0])
        self.log = Path(log)
        self.reset = False
        self.last_q = None
        self.timings = {}
        model = model_data(motion, low, high, rates)
        command = ['/bin/bash', str(HERE/'worker.sh'), name]
        if name == 'rmpflow':
            from sim_ros2.official.rmp_model import environment
            command.append(str(Path(sys.executable).resolve().parents[3]))
            model.update(environment(motion.guard) if simulation else dict(spheres=[]))
            model['velocity'] = float(np.deg2rad(min(rates)))
            if combined:
                model['joint_tuning'] = 'sim' if simulation else 'pico'
        with self.log.open('w') as errors:
            self.proc = subprocess.Popen(command,
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=errors, env={'PATH':'/usr/bin:/bin'}, bufsize=0)
        try:
            if self.exchange(model, 25) != 'ready':
                raise RuntimeError('Solver did not initialize')
        except BaseException:
            self.close()
            raise

    def exchange(self, data, timeout):
        self.proc.stdin.write((json.dumps(data, allow_nan=False)+'\n').encode())
        deadline = time.monotonic()+timeout
        while True:
            if not select.select([self.proc.stdout], [], [], max(0., deadline-time.monotonic()))[0]:
                raise TimeoutError(f'Solver did not respond. See {self.log}')
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f'Solver failed. See {self.log}')
            if line.startswith(b'@'):
                return json.loads(line[1:])

    def plan(self, q, target, previous, *, velocity=None):
        p, r, _ = self.motion.tool(0, q)
        current = self.world_to_base @ pose(p, r)
        goal = self.world_to_base @ pose(*target)
        rot = Rotation.from_matrix(goal[:3,:3] @ current[:3,:3].T).as_rotvec()
        twist = np.r_[goal[:3,3] - current[:3,3], rot] / PERIOD
        if velocity is None:
            velocity = np.zeros(6) if self.reset or self.last_q is None else (q-self.last_q)/PERIOD
        # Placo's velocity limit is relative to the measurement. Include the
        # last buffered command too, since PhysX follows it with finite delay.
        lower = np.maximum(self.low, np.maximum(q, previous) - self.step)
        upper = np.minimum(self.high, np.minimum(q, previous) + self.step)
        if np.any(lower > upper):
            raise ValueError('No common joint step from feedback and command')
        reply = self.exchange(dict(q=q.tolist(), current=current.tolist(), goal=goal.tolist(),
                                   lower=lower.tolist(), upper=upper.tolist(),
                                   velocity=velocity.tolist(), twist=twist.tolist(), regrip=self.reset), 2)
        self.last_q = q.copy()
        self.reset = False
        self.timings = {k: reply[k] for k in ('scene_ms','twist_to_command_ms') if k in reply}
        code = reply.get('status', 0)
        if code not in (0, 1, 3, 6):
            reason = {2: 'singularity', 4: 'collision', 5: 'joint bound'}.get(code, 'invalid status')
            raise ValueError(f'MoveIt Servo halt {code} ({reason})')
        out = np.asarray(reply['q'], dtype=float)
        if out.shape != (6,) or not np.isfinite(out).all():
            raise ValueError('Invalid solver response')
        travel = np.flatnonzero((out < self.low) | (out > self.high))
        if travel.size:
            j = travel[0]
            raise ValueError(f'Solver outside joint travel J{j+1} at {out[j]:.4f} deg')
        change = np.maximum(abs(out-q), abs(out-previous))
        if np.any(change>self.step+1e-5):
            j = np.argmax(change-self.step)
            raise ValueError(f'Solver outside joint rate budget J{j+1} '
                             f'{change[j]:.4f} > {self.step[j]:.4f} deg')
        return out

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()
