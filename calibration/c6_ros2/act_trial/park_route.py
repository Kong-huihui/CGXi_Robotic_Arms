"""Empty, fully open AG-105. Plan from a fresh pose in workcell coordinates."""
import numpy as np
from scipy.spatial.transform import Rotation, Slerp
from sim_ros2.pico_right import midpoint
from sim_ros2.pico_motion import Motion
from parking import GAP, PARK, STEPS


def fixed_tool(model, limits, q, tips):
    links = model.forward(model.angles(np.array([[*q, GAP]])))[0]
    offset = np.linalg.solve(links[7], np.r_[midpoint(links, tips), 1.])
    return Motion(model, limits, q, offset)


def route(m, q):
    start, r0, _ = m.tool(0, q)
    goal, r1, _ = m.tool(0, np.array(PARK))
    # Keep the release orientation until over the pickup area.
    z = max(.944, start[2])
    points = []
    for n, end, rot in [(20, np.r_[start[:2], z], r0),
                        (160, np.r_[goal[:2], z], r0), (60, goal, r1)]:
        arc = Slerp([0., 1.], Rotation.from_quat([r0.as_quat(), rot.as_quat()]))
        for i in range(1, n+1):
            u = i/n
            f = u**3*(10-15*u+6*u*u)
            target = start + f*(end-start)
            orientation = arc(f)
            q = m.solve(0, q, target, orientation)
            p, r, _ = m.tool(0, q)
            np.testing.assert_allclose(p, target, atol=2e-6, rtol=0)
            if (r*orientation.inv()).magnitude() >= 2e-5:
                raise ValueError("return orientation did not converge")
            points.append(q)
        start, r0 = end, rot
    if len(points) != STEPS:
        raise ValueError("unexpected route length")
    np.testing.assert_allclose(points[-1], PARK, atol=.002, rtol=0)
    points[-1] = np.array(PARK)
    return np.array(points)
