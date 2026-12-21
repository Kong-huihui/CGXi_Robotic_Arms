"""Vertical pick path for the left wall-mounted G6. Units are metres and degrees."""
import math
import numpy as np

from milk_frog import X, Y, TOY

LIFT = .135
GRIP_Z = .899
WIDTH = .100
DURATION = 19.


def pose(height):
    # With J2+J3+J4 = 0 and J5 = -J1 the gripper stays vertical.
    # The 113.3 mm offset is before the wrist roll, so rotate it with J1.
    link = math.hypot(.064, .058191)
    arm = math.sqrt(link*link - (WIDTH/2-.0085)**2)
    wrist = .3632603 - .1133 + .023 + arm
    x, z = X + .4000225, GRIP_Z + height + wrist - 1.4
    reach = math.sqrt(x*x + z*z - .1133**2)
    forward = .279 - .1607 - .099 - Y
    q1 = math.atan2(z, x) + math.atan2(.1133, reach)
    q3 = math.acos((reach*reach+forward*forward-.425**2-.393**2)/(2*.425*.393))
    q2 = -math.atan2(reach, forward)-math.atan2(.393*math.sin(q3), .425+.393*math.cos(q3))
    return np.rad2deg([q1, q2, q3, -q3-q2, -q1, math.pi/2])


def smooth(t, a, b):
    x = max(0., min((t-a)/(b-a), 1.))
    return x*x*(3-2*x)


def path(t):
    approach = smooth(t, .35, 5.45)
    level = 1 - smooth(t, 5.8, 7.55) + smooth(t, 9.25, 11.2) - smooth(t, 13.4, 15.35) + smooth(t, 16.7, 18.8)
    width = .145 - .051*(smooth(t, 7.9, 9.) - smooth(t, 15.8, 16.55))
    phase = next(name for end, name in ((5.8, "Approach"), (7.9, "Lower"), (9.25, "Grasp"),
        (11.2, "Lift"), (13.4, "Hold"), (15.8, "Place"), (16.7, "Release"), (19., "Retreat"), (math.inf, "Done")) if t < end)
    return approach * pose(level * LIFT), width, phase


class Pick:
    def __init__(self, ctrl):
        self.ctrl = ctrl
        self.left = ctrl.arms[0]
        self.view = self.left.view
        self.pads = [self.view.link_paths[0].index("/World/LeftArm/AG105_"+side+"Pad") for side in ("Left", "Right")]
        self.toy = ctrl.physics.create_rigid_body_view(TOY)
        assert self.toy.count == 1
        self.time = 0.
        self.phase = ""
        self.baseline = .8
        self.contacts = [0, 0]
        self.forces = [[], []]
        self.pad_paths = [self.view.link_paths[0][i] for i in self.pads]
        import omni.physx
        from pxr import PhysicsSchemaTools
        def contact(headers, data):
            for h in headers:
                if not h.num_contact_data:
                    continue
                actors = {str(PhysicsSchemaTools.intToSdfPath(v)) for v in (h.actor0, h.actor1)}
                if TOY not in actors:
                    continue
                for i, pad in enumerate(self.pad_paths):
                    if pad in actors:
                        start = h.contact_data_offset
                        impulse = sum((np.asarray(data[k].impulse) for k in range(
                            start, start+h.num_contact_data)), np.zeros(3))
                        force = float(np.linalg.norm(impulse)) / ctrl.physics_dt
                        if force > .01 and 11.5 < self.time < 13.2:
                            self.contacts[i] += 1
                            self.forces[i].append(force)
        self.events = omni.physx.get_physx_simulation_interface().subscribe_contact_report_events(contact)


    def observation(self):
        links = self.view.get_link_transforms()[0, self.pads, :3]
        obj = self.toy.get_transforms()[0].copy()
        return obj, links.mean(0), np.linalg.norm(links[0]-links[1])-.015

    def step(self, dt):
        self.time = (self.ctrl.physics_steps + 1) * dt
        self.ctrl.step(self.control_point)

    def control_point(self):
        arm, width, self.phase = path(self.time)
        self.ctrl.goal[0] = arm
        self.ctrl.goal[1] = 0
        return width, None


def test(ctrl, loop):
    loop.pick = pick = Pick(ctrl)
    ctrl.mode = "pick"
    heights = []
    for i in range(1170):
        loop.update()
        obj, pad, gap = pick.observation()
        heights.append(obj[2])
        if i%30 == 29:
            print(f"FROG {pick.time:5.2f} {pick.phase:10} toy {obj[:3].round(4)} pad {pad.round(4)} width {gap*1000:.2f} qerr {np.max(abs(ctrl.actual[0]-ctrl.goal[0])):.2f}", flush=True)
    print('HEIGHT', min(heights[690:790]), max(heights), obj, flush=True)
    assert min(heights[690:790]) > .91 and abs(obj[2]-.8)<.003
    assert np.linalg.norm(obj[:2]-[X,Y]) < .02
    print("CONTACT_SAMPLES", pick.contacts, flush=True)
    assert min(pick.contacts) >= 20
    print("PAD_NEWTONS", [round(float(np.median(f)), 2) for f in pick.forces], flush=True)
    print("FROG_PICK_VERIFIED", flush=True)


class PickDisplay:
    """Run the pick once and optionally save images from the actual Kit viewport."""
    def __init__(self, ctrl, recording=None):
        self.pick = Pick(ctrl)
        ctrl.mode = "pick"
        self.recording = recording
        self.next_frame = 0
        self.jobs = []
        self.last_phase = ""
        if recording:
            recording.mkdir(exist_ok=True)
        self.last_height = 0.

    def close(self):
        self.pick.events = None

    def refresh(self):
        t = self.pick.time
        obj, pad, gap = self.pick.observation()
        self.last_height = 1000*(float(obj[2]) - self.pick.baseline)
        if self.last_phase != self.pick.phase:
            print("G6_PICK", self.pick.phase, "lift_mm", round(self.last_height, 2),
                  "width_mm", round(float(gap)*1000, 2), "contacts", self.pick.contacts, flush=True)
            self.last_phase = self.pick.phase
        if self.recording and self.next_frame < 20*24 and t*24 >= self.next_frame:
            from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
            outfile = self.recording / f"{self.next_frame:04d}.png"
            self.jobs.append(capture_viewport_to_file(get_active_viewport(), file_path=str(outfile)))
            self.jobs = self.jobs[-20:]
            self.next_frame += 1
        if t >= 20.15:
            self.pick.ctrl.change("hold")
            print("G6_PICK_DONE", np.round(obj[:3], 5), self.pick.contacts, flush=True)
