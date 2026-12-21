"""Humble client/driver pair for Isaac only. No SDK or hardware adapter."""
import functools
import gc
import time
import numpy as np
import rclpy
from rclpy.executors import SingleThreadedExecutor
from sensor_msgs.msg import JointState
from std_srvs.srv import Trigger
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

from calibration.c6_ros2.link import Pair, NAMES

SIDES = ('left', 'right')
JAW = ['AG105_gap']
PERIOD = 0.05


def timed_call(fn):
    """Keep cyclic GC outside the two synchronous DDS requests."""
    @functools.wraps(fn)
    def call(*args, **kwargs):
        enabled = gc.isenabled()
        if enabled:
            gc.disable()
        try:
            return fn(*args, **kwargs)
        finally:
            if enabled:
                gc.enable()
    return call


def trajectory(stamp, names, positions):
    msg = JointTrajectory(joint_names=names, points=[JointTrajectoryPoint(positions=positions)])
    msg.header.stamp = stamp
    return msg


class SimArm(Pair):
    """Reuse C6 frame, sample, stamp and exact goal checks, with sim-only endpoints."""
    def __init__(self, side, read):
        if side not in SIDES:
            raise ValueError("Invalid sim side")
        self.read, self.index = read, 0
        self.ns = '/cgxi/sim/' + side
        self.driver = rclpy.create_node('c6_feedback', namespace=self.ns, use_global_arguments=False)
        self.pc = rclpy.create_node('c6_monitor', namespace=self.ns, use_global_arguments=False)
        self.executor = SingleThreadedExecutor()
        for node in (self.driver, self.pc):
            self.executor.add_node(node)
        self.driver.create_service(Trigger, 'read_state', self._sample)
        self.client = self.pc.create_client(Trigger, 'read_state')
        self.pubs, self.inbox, self.expected = {}, {}, {}
        for topic in ('joint_states', 'controller_target'):
            self.pubs[topic] = self.driver.create_publisher(JointState, topic, 1)
            self.pc.create_subscription(JointState, topic, self._collect(topic), 1)
        self.command = self.pc.create_publisher(JointTrajectory, 'trial_goal', 1)
        self.gripper = self.pc.create_publisher(JointTrajectory, 'gripper_goal', 1)
        self.sent = self.received = self.jaw_sent = self.jaw_received = None
        self.driver.create_subscription(JointTrajectory, 'trial_goal', self._receive_goal, 1)
        self.driver.create_subscription(JointTrajectory, 'gripper_goal', self._receive_gap, 1)
        self.ready()
        self._wait(lambda: self.gripper.get_subscription_count() == 1, time.monotonic()+3)

    def _receive_gap(self, msg):
        if self.jaw_received is not None or self.jaw_sent is None or msg != self.jaw_sent:
            raise ValueError('Unsolicited, stale or changed gripper goal')
        self.jaw_received = msg

    def publish(self, stamp, point):
        if (self.sent is not None or self.command.get_subscription_count() != 1
                or self.gripper.get_subscription_count() != 1):
            raise ValueError('ROS endpoints missing, duplicated or pending')
        self.sent = trajectory(stamp, NAMES, np.deg2rad(point[:6]).tolist())
        self.jaw_sent = trajectory(stamp, JAW, [float(point[6])])
        self.command.publish(self.sent)
        self.gripper.publish(self.jaw_sent)

    def receive(self, deadline):
        self._wait(lambda: self.received is not None and self.jaw_received is not None, deadline)
        q = np.rad2deg(self.received.points[0].positions)
        gap = self.jaw_received.points[0].positions[0]
        self.sent = self.received = self.jaw_sent = self.jaw_received = None
        return [*q, gap]


class Bus:
    """Require every configured arm, gripper and fresh feedback on each tick."""
    def __init__(self, readers, sides=SIDES):
        if sides not in (SIDES, ("right",)) or len(readers) != len(sides):
            raise ValueError("Mismatch between simulated arms and readers")
        self.sides = sides
        self.arms = []
        self.fault = None
        self.tick = 0
        self.pending = None
        self.last_stamp = -1
        try:
            for i, side in enumerate(sides):
                self.arms.append(SimArm(side, readers[i]))
        except Exception:
            self.close()
            raise

    def close(self):
        for arm in self.arms:
            arm.close()
        self.arms.clear()

    def check(self, tick):
        if self.fault is not None or tick != self.tick or len(self.arms) != len(self.sides):
            raise ValueError('ROS transport stopped or tick out of sequence')

    @timed_call
    def feedback(self, tick):
        try:
            self.check(tick)
            if self.pending is not None:
                raise ValueError('Duplicate read')
            start = time.monotonic()
            rows = [arm.frame(tick, start+PERIOD) for arm in self.arms]
            for row in rows:
                if (not np.isfinite([*row['q_deg'], *row['target_deg'], row['gap_mm']]).all()
                        or not -1 <= row['gap_mm'] <= 147):
                    raise ValueError('Invalid ROS feedback')
            self.pending = (rows, time.monotonic()-start)
            return np.array([[*r['q_deg'], r['gap_mm']] for r in rows])
        except Exception as error:
            self.fault = error
            raise

    @timed_call
    def exchange(self, tick, point):
        try:
            self.check(tick)
            if self.pending is None:
                raise ValueError('Missing ROS feedback')
            if (point.shape != (len(self.sides), 7) or not np.isfinite(point).all()
                    or np.any(point[:, 6] < .00005) or np.any(point[:, 6] > .145)):
                raise ValueError('Invalid synchronized goal')
            rows, read_s = self.pending
            start = time.monotonic()
            deadline = start + PERIOD - read_s
            now = self.arms[0].pc.get_clock().now()
            if now.nanoseconds <= self.last_stamp:
                raise ValueError('ROS clock repeated or regressed')
            self.last_stamp = now.nanoseconds
            stamp = now.to_msg()
            for arm, p in zip(self.arms, point):
                arm.publish(stamp, p)
            decoded = np.array([arm.receive(deadline) for arm in self.arms])
            if not np.allclose(decoded, point, atol=1e-11, rtol=0):
                raise ValueError('ROS conversion mismatch')
            end = time.monotonic()
            if end >= deadline:
                raise TimeoutError(f'ROS transport exceeded one point period at {tick}, '
                                   f'read {read_s*1000:.3f} ms, goal {(end-start)*1000:.3f} ms')
            self.pending = None
            self.tick += 1
            return decoded, dict(tick=tick, stamp_ns=self.last_stamp, feedback=rows,
                                 read_ms=1000*read_s, goal_ms=1000*(end-start),
                                 received_deg_m=decoded.tolist())
        except Exception as error:
            self.fault = error
            raise
