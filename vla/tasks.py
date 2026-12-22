"""One instruction, twenty demonstrations. Bench coordinates are in metres."""
from dataclasses import dataclass

INSTRUCTION = "左臂抓起黄色毛绒玩偶，递给右臂，右臂把玩偶放到桌面右侧的固定位置。"
GOAL = (.205, -.272)
# A 4x4 training grid and four interleaved, previously unseen starts.
STARTS_MM = [(x,y) for x in (-179,-159,-139,-119) for y in (-290,-278,-266,-254)]
STARTS_MM += [(-170,-283),(-151,-261),(-132,-279),(-144,-272)]


@dataclass(frozen=True)
class Task:
    episode: int
    split: str
    instruction: str
    start: tuple
    meet: tuple
    goal: tuple
    arc: float


def tasks():
    result = []
    for i,(x,y) in enumerate(STARTS_MM):
        # Smooth variation keeps the task learnable with a small number of examples.
        a, b = (x+149)/30., (y+272)/18.
        meet = (.010*a-.003*b, -.272+.006*b, .133+.006*a+.005*b)
        arc = .007*a-.004*b
        result.append(Task(i, "train" if i<16 else "val", INSTRUCTION,
                           (x/1000.,y/1000.), meet, GOAL, arc))
    return result


def trajectory(task, t):
    from handoff import solve, ramp, CONTACT_WIDTH, plan
    import numpy as np

    x, y = task.start
    mx, my, h = task.meet
    gx, gy = task.goal
    a, b = ramp(t, 10.9, 12.8), ramp(t, 17.7, 20.3)
    lx = x+(mx-x)*a - .14*ramp(t, 17.5, 19.8)
    ly = y+(my-y)*a + task.arc*4*a*(1-a)
    lh = h*(1.-ramp(t, 5.85, 7.55)+ramp(t, 9.85, 11.90)) + .065*ramp(t, 17., 18.2)
    rx = mx+.011+.154*(1.-ramp(t, 12.8, 14.25))+(gx-mx)*b+.15*ramp(t, 24.2, 26.)
    ry = my+(gy-my)*b - task.arc*4*b*(1-b)
    rh = h*(1.-ramp(t, 20.3, 22.55)) + abs(task.arc)*4*b*(1-b)
    _, gaps, phase = plan(t, plush=True)
    width = np.minimum(gaps, CONTACT_WIDTH)
    q = np.stack([solve(0, lx, lh, width[0], ly), solve(1, rx, rh, width[1], ry)])
    return q*ramp(t, .4, 5.65), gaps, phase
