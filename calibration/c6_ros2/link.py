"""Local ROS 2 Humble transport for a bounded diagnostic, with a paired PC client."""
import json
import time

import numpy as np
import rclpy
from rclpy.executors import SingleThreadedExecutor
from sensor_msgs.msg import JointState
from std_srvs.srv import Trigger
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

NAMES = [f"G6_joint{i}" for i in range(1, 7)]


def angles(msg):
    if msg.name != NAMES or len(msg.position) != 6 or not np.isfinite(msg.position).all():
        raise ValueError("invalid JointState")
    return np.rad2deg(msg.position).tolist()


class Pair:
    """One ROS request per feedback group. Callbacks never move the robot."""
    def __init__(self, read, *, mock=False, goal=False):
        self.read = read
        self.index = 0
        self.sent = self.received = None
        self.ns = "/cgxi/mock_right" if mock else "/cgxi/right"
        self.driver = rclpy.create_node("c6_feedback", namespace=self.ns)
        self.pc = rclpy.create_node("c6_monitor", namespace=self.ns)
        self.executor = SingleThreadedExecutor()
        for node in (self.driver, self.pc):
            self.executor.add_node(node)
        self.driver.create_service(Trigger, "read_state", self._sample)
        self.client = self.pc.create_client(Trigger, "read_state")
        self.pubs = {}
        self.inbox = {}
        self.expected = {}
        for topic in ("joint_states", "controller_target"):
            self.pubs[topic] = self.driver.create_publisher(JointState, topic, 1)
            self.pc.create_subscription(JointState, topic, self._collect(topic), 1)
        if goal:
            self.command = self.pc.create_publisher(JointTrajectory, "trial_goal", 1)
            self.driver.create_subscription(JointTrajectory, "trial_goal", self._receive_goal, 1)

    def _collect(self, topic):
        def receive(msg):
            if topic in self.inbox or self.expected.get(topic) != msg:
                raise ValueError("duplicate or foreign ROS feedback")
            self.inbox[topic] = msg
        return receive

    def _sample(self, request, response):
        start = time.monotonic()
        row = self.read()
        end = time.monotonic()
        stamp = self.driver.get_clock().now().to_msg()
        for name, key in (("joint_states", "q_deg"), ("controller_target", "target_deg")):
            if key in row:
                msg = JointState(name=NAMES, position=np.deg2rad(row.pop(key)).tolist())
                msg.header.stamp = stamp
                angles(msg)
                self.expected[name] = msg
                self.pubs[name].publish(msg)
        row.update(index=self.index, started=start, received=end, stamp=[stamp.sec, stamp.nanosec])
        response.message = json.dumps(row, allow_nan=False)
        self.reply = response.message
        response.success = True
        self.index += 1
        return response

    def _receive_goal(self, msg):
        if self.received is not None or self.sent is None or self.sent != msg:
            raise ValueError("unsolicited or changed trial goal")
        self.received = msg

    def _wait(self, predicate, deadline):
        while not predicate():
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                raise TimeoutError("ROS round trip expired")
            self.executor.spin_once(timeout_sec=remaining)

    def ready(self):
        pubs = list(self.pubs.values())
        if hasattr(self, "command"):
            pubs.append(self.command)
        until = time.monotonic()+3
        while not (self.client.service_is_ready() and all(p.get_subscription_count() for p in pubs)):
            if time.monotonic() >= until:
                raise TimeoutError("ROS endpoints not discovered")
            time.sleep(.01)

    def goal(self, q_deg):
        # One fixed, immediate endpoint. No external publisher can change its value.
        if self.sent is not None or self.command.get_subscription_count() != 1:
            raise ValueError("trial already attempted or conflicting subscriber")
        point = JointTrajectoryPoint(positions=np.deg2rad(q_deg).tolist())
        self.sent = JointTrajectory(joint_names=NAMES, points=[point])
        self.sent.header.stamp = self.pc.get_clock().now().to_msg()
        self.command.publish(self.sent)
        self._wait(lambda: self.received is not None, time.monotonic()+.5)
        return np.rad2deg(self.received.points[0].positions)

    def frame(self, index, deadline, *, target=True):
        if self.inbox or self.index != index:
            raise ValueError("unexpected frame or extra read request")
        future = self.client.call_async(Trigger.Request())
        expected = {"joint_states", "controller_target"} if target else {"joint_states"}
        self._wait(lambda: future.done() and self.inbox.keys() == expected, deadline)
        response = future.result()
        row = json.loads(response.message)
        if (not response.success or response.message != self.reply
                or row["index"] != index or self.index != index+1):
            raise ValueError("unmatched ROS reply")
        for topic, msg in self.inbox.items():
            if [msg.header.stamp.sec, msg.header.stamp.nanosec] != row["stamp"]:
                raise ValueError("joint sample stamp mismatch")
            row["q_deg" if topic == "joint_states" else "target_deg"] = angles(msg)
        self.inbox.clear()
        self.expected.clear()
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("late ROS feedback")
        return row

    def close(self):
        self.executor.shutdown()
        self.pc.destroy_node()
        self.driver.destroy_node()
