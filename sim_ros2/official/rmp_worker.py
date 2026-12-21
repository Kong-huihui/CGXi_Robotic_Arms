"""NVIDIA Lula RMPflow in a separate, network-isolated Isaac Python runtime."""
import json
from pathlib import Path
import sys

import lula
import numpy as np
import yaml


def reply(value):
    print('@'+json.dumps(value, allow_nan=False), flush=True)


def create(model):
    sim = Path(sys.executable).resolve().parents[3]
    template = (sim/'exts/isaacsim.robot_motion.motion_generation/motion_policy_configs'
                /'universal_robots/ur5e/rmpflow/ur5e_rmpflow_config.yaml')
    # Reuse Lula's six-axis policy terms only. All transforms, limits and
    # geometry come from our calibrated CGXi model, not the example robot.
    cfg = yaml.safe_load(template.read_text())
    cfg['body_cylinders'] = []
    cfg['body_collision_controllers'] = []
    params = cfg['rmp_params']
    params['joint_velocity_cap_rmp']['max_velocity'] = model['velocity']
    if model.get('joint_tuning'):
        params['cspace_target_rmp'].update(metric_scalar=250., position_gain=100., damping_gain=50.)
        print('RMP_TUNING', model['joint_tuning'], params['cspace_target_rmp'], file=sys.stderr, flush=True)
    desc = dict(api_version=1.0, cspace=model['names'], default_q=[0.]*6,
                cspace_to_urdf_rules=[], collision_spheres=model['spheres'])
    robot = lula.load_robot_from_memory(yaml.safe_dump(desc), model['kinematic_urdf'])
    kin = robot.kinematics()
    if [robot.c_space_coord_name(i) for i in range(robot.num_c_space_coords())] != model['names']:
        raise ValueError('Lula joint order mismatch')
    world = lula.create_world()
    if model['spheres']:
        slab = lula.create_obstacle(lula.Obstacle.Type.CUBE)
        slab.set_attribute(lula.Obstacle.Attribute.SIDE_LENGTHS, np.array([4.,4.,.1]))
        world.add_obstacle(slab, lula.Pose3(np.array(model['table'])))
    config = lula.create_rmpflow_config_from_memory(
        yaml.safe_dump(cfg), robot, model['tip'], world.add_world_view())
    policy = lula.create_rmpflow(config)
    policy.update_world_view()
    print('LULA_RMPFLOW', model['tip'], policy.num_collision_spheres(), file=sys.stderr)
    return robot, kin, world, policy


def main():
    model = json.loads(input())
    combined = model.get('joint_tuning')
    if combined:
        if combined not in ('sim','pico') or bool(model['spheres']) != (combined == 'sim'):
            raise ValueError('Unexpected RMPflow geometry for this profile')
        from replay.conditioning import adjust
    anchor = None
    robot, kin, world, policy = create(model)
    dt = 1./240
    steps = round(model['period']/dt)
    if steps != 12:
        raise ValueError('RMPflow requires 20 Hz inputs')
    reply('ready')
    for line in sys.stdin:
        req = json.loads(line)
        q = np.radians(req['q'])
        v = np.radians(req['velocity'])
        actual = kin.pose(q, model['tip']).matrix()
        np.testing.assert_allclose(actual, req['current'], rtol=0, atol=1e-6)
        target = np.array(req['goal'])
        reference = q.copy()
        if combined:
            # Use the measured base angle at each takeover as a soft reference.
            if anchor is None or req['regrip']:
                anchor = q[0]
            reference[0] = anchor
            initial = q.copy()
        policy.set_cspace_attractor(reference)
        policy.set_end_effector_position_attractor(target[:3,3].copy())
        policy.set_end_effector_orientation_attractor(lula.Rotation3(target[:3,:3].copy()))
        a = np.zeros(6)
        for _ in range(steps):
            policy.eval_accel(q, v, a)
            q += v*dt
            v += a*dt
        if combined:
            q = adjust(kin, model['tip'], initial, q)
        reply(dict(q=np.degrees(q).tolist()))


if __name__ == '__main__':
    main()
