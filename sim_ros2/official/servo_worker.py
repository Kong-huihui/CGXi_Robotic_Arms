"""Humble Servo, one Twist and one checked JointTrajectory per simulated tick."""
import json
import math
from pathlib import Path
import signal
import subprocess
import sys
import time

import yaml
import rclpy
from geometry_msgs.msg import TwistStamped
from moveit_msgs.srv import GetPlanningScene
from sensor_msgs.msg import JointState
from std_msgs.msg import Int8
from std_srvs.srv import Trigger, SetBool
from trajectory_msgs.msg import JointTrajectory

ROS = Path('/opt/ros/humble')
CONFIG = Path('/vendor/robot_moveit_config/config')


def parameters(model):
    config = yaml.safe_load((ROS/'share/moveit_servo/config/panda_simulated_config.yaml').read_text())
    solver = yaml.safe_load((CONFIG/'kinematics.yaml').read_text())
    if solver[model['group']]['kinematics_solver'] != 'kdl_kinematics_plugin/KDLKinematicsPlugin':
        raise RuntimeError('Unexpected CGXi solver')
    config.update(move_group_name=model['group'], planning_frame=model['base'],
                  ee_frame_name=model['tip'], robot_link_command_frame=model['base'],
                  command_in_type='speed_units', publish_period=model['period'],
                  low_latency_mode=True, num_outgoing_halt_msgs_to_publish=0,
                  command_out_topic='/bench/trajectory', status_topic='/bench/status',
                  cartesian_command_in_topic='/bench/twist', joint_topic='/bench/joints')
    params = dict(robot_description=' '.join(model['urdf'].split()),
                  robot_description_semantic=' '.join(model['srdf'].split()),
                  robot_description_kinematics=solver, moveit_servo=config)
    path = Path('/tmp/params.yaml')
    path.write_text(yaml.safe_dump({'/servo_node': {'ros__parameters': params}}, width=100000))
    return str(path)


def reply(data):
    print('@'+json.dumps(data, allow_nan=False), flush=True)


def run(node, proc, model):
    joints = node.create_publisher(JointState, '/bench/joints', 1)
    twists = node.create_publisher(TwistStamped, '/bench/twist', 1)
    output, status = [], []
    node.create_subscription(JointTrajectory, '/bench/trajectory', output.append, 1)
    node.create_subscription(Int8, '/bench/status', status.append, 1)
    start = node.create_client(Trigger, '/servo_node/start_servo')
    pause = node.create_client(SetBool, '/servo_node/pause')
    scene = node.create_client(GetPlanningScene, '/get_planning_scene')
    names = model['names']

    def wait(ready, timeout=1.):
        deadline = time.monotonic()+timeout
        while not ready():
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError('No matching Servo response')
            rclpy.spin_once(node, timeout_sec=.01)

    def request(client, msg):
        future = client.call_async(msg)
        wait(future.done)
        return future.result()

    def command(data):
        msg = TwistStamped()
        msg.header.stamp = node.get_clock().now().to_msg()
        msg.header.frame_id = model['base']
        msg.twist.linear.x, msg.twist.linear.y, msg.twist.linear.z = data[:3]
        msg.twist.angular.x, msg.twist.angular.y, msg.twist.angular.z = data[3:]
        twists.publish(msg)

    wait(lambda: start.service_is_ready() and pause.service_is_ready() and scene.service_is_ready() and
         joints.get_subscription_count() and twists.get_subscription_count() and
         node.count_publishers('/bench/trajectory') and node.count_publishers('/bench/status'), 15.)
    if 'libmoveit_kdl_kinematics_plugin.so' not in Path(f'/proc/{proc.pid}/maps').read_text():
        raise RuntimeError('MoveIt did not load the CGXi KDL plugin')
    print('KDL_PLUGIN_LOADED', model['group'], model['tip'], file=sys.stderr)
    # Confirm the state service is processing messages before the first sample.
    request(scene, GetPlanningScene.Request())
    reply('ready')
    first = True
    query = GetPlanningScene.Request()
    query.components.components = query.components.ROBOT_STATE
    for line in sys.stdin:
        req = json.loads(line)
        begin = time.perf_counter()
        sample = JointState()
        sample.name = names
        sample.position = list(map(math.radians, req['q']))
        sample.velocity = [0.]*6
        sample.header.stamp = node.get_clock().now().to_msg()
        joints.publish(sample)
        # State and Twist use separate DDS topics. Confirm the actual scene
        # consumed this sample before sending the next twist, even in replay.
        deadline = time.monotonic()+.6
        refresh = time.monotonic()+.02
        while True:
            state = request(scene, query).scene.robot_state.joint_state
            positions = dict(zip(state.name, state.position))
            if all(abs(positions.get(n, math.inf)-v)<1e-7 for n,v in zip(names, sample.position)):
                break
            if time.monotonic()>deadline:
                raise RuntimeError(f'Servo scene joint feedback mismatch {positions} vs {sample.position}')
            # The simulator is frozen during the handshake. Continue publishing
            # its measured JointState to the best-effort monitor, never a Twist.
            if time.monotonic() >= refresh:
                sample.header.stamp = node.get_clock().now().to_msg()
                joints.publish(sample)
                refresh = time.monotonic()+.02
            time.sleep(.002)
        sync_ms = (time.perf_counter()-begin)*1000
        if first:
            if not request(start, Trigger.Request()).success:
                raise RuntimeError('Servo refused start')
            command([0.]*6)
            wait(lambda: bool(status))
            first = False
        elif req['regrip']:
            # A paused Servo cycle resets its filters to this grip’s measured joints.
            if not request(pause, SetBool.Request(data=True)).success:
                raise RuntimeError('Servo could not pause for regrip')
            status.clear()
            command([0.]*6)
            wait(lambda: bool(status))
            if not request(pause, SetBool.Request(data=False)).success:
                raise RuntimeError('Servo could not resume after regrip')
        output.clear()
        status.clear()
        stamp = time.perf_counter()
        command(req['twist'])
        wait(lambda: bool(output) and bool(status))
        msg = output.pop()
        if msg.joint_names != names or len(msg.points) != 1 or len(msg.points[0].positions) != 6:
            raise RuntimeError('Unexpected Servo trajectory')
        reply(dict(q=list(map(math.degrees,msg.points[0].positions)), status=status[-1].data,
                   scene_ms=sync_ms, twist_to_command_ms=(time.perf_counter()-stamp)*1000))


if __name__ == '__main__':
    model = json.loads(input())
    rclpy.init(args=[])
    node = rclpy.create_node('cgxi_offline_replay')
    proc = subprocess.Popen(['/out/cgxi_servo', '--ros-args',
                             '--params-file', parameters(model)], stdout=sys.stderr)
    try:
        run(node, proc, model)
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=2.)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        node.destroy_node()
        rclpy.shutdown()
