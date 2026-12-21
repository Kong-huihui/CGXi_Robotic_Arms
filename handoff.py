"""Two independently driven G6 arms. Transfer depends on real PhysX contacts."""
import math
import numpy as np
from yellow_toy import TOY, X, Y
from plush import CLOSED_GAPS, LINKS

FINAL_X = .205
LEVEL = .133
CONTACT_WIDTH = (.044, .086)
GRIP_HEIGHT = (.150, .086)
END = 26.5


def ramp(t, a, b):
    x = max(0., min((t-a)/(b-a), 1.))
    return x*x*(3.-2.*x)


def solve(side, tx, height, width=None, y=Y):
    """Solve the planar elbow after removing wrist length and base roll."""
    lateral = (CONTACT_WIDTH[side] if width is None else width)/2 - .0085
    wrist = .3632603 - .1133 + .023 + math.sqrt(.064**2 + .058191**2 - lateral**2)
    x = tx + (.4000225 if side == 0 else wrist-.4000225)
    z = .800 + GRIP_HEIGHT[side] + height - 1.4 + (wrist if side == 0 else 0.)
    r = math.sqrt(x*x + z*z - .1133**2)
    q1 = math.atan2(z,x) + math.atan2(.1133,r)
    f = .279-.1607-.099-y
    q3 = math.acos((r*r+f*f-.425**2-.393**2)/(2*.425*.393))
    q2 = -math.atan2(r,f) - math.atan2(.393*math.sin(q3),.425+.393*math.cos(q3))
    return np.rad2deg([q1,q2,q3,-q3-q2,-q1-side*math.pi/2,(1-side)*math.pi/2])


def plan(t, plush=False):
    lx = X * (1.-ramp(t, 10.9, 12.8)) - .14*ramp(t, 17.5, 19.8)
    lh = LEVEL*(1.-ramp(t, 5.85, 7.55)+ramp(t,9.85,11.90)) + .075*ramp(t,17.,18.2)
    rx = .011 + .154*(1.-ramp(t, 12.8,14.25)) + FINAL_X*ramp(t,17.7,20.3) + .15*ramp(t,24.2,26.)
    rh = LEVEL*(1.-ramp(t,20.3,22.55))
    closed = CLOSED_GAPS if plush else (.038, .080)
    gaps = [.145-(.145-closed[0])*(ramp(t,7.9,9.5)-ramp(t,15.75,17.)),
            .145-(.145-closed[1])*(ramp(t,14.40,15.50)-ramp(t,22.9,24.))]
    widths = np.minimum(gaps, CONTACT_WIDTH) if plush else CONTACT_WIDTH
    angles = np.stack([solve(0,lx,lh,widths[0]),solve(1,rx,rh,widths[1])]) * ramp(t,.4,5.65)
    name = next(label for end,label in [(5.8,"Approach"),(7.9,"Lower"),(9.85,"Left grip"),
        (12.8,"Lift"),(14.4,"Meet"),(15.75,"Right grip"),(17.7,"Transfer"),
        (20.3,"Carry"),(22.9,"Place"),(24.2,"Release"),(26.,"Retreat"),(math.inf,"Done")] if t<end)
    return angles, gaps, name


class Handoff:
    def __init__(self, ctrl):
        import omni.physx
        from pxr import PhysicsSchemaTools
        self.ctrl = ctrl
        self.toy = ctrl.physics.create_rigid_body_view(TOY)
        assert self.toy.count == 1
        self.filling = None
        if ctrl.plush:
            self.filling = ctrl.physics.create_articulation_view(TOY)
            names = self.filling.get_metatype(0).dof_names
            self.indices = [names.index("Spring"+path.split("/")[-1]) for path in LINKS]
        self.time = 0.
        self.phase = ""
        self.pads = []
        paths = {}
        self.seen = np.full((2,2), -1.)
        self.counts = np.zeros((2,2), dtype=int)
        self.impulses = np.zeros((2, 2, 3))
        self.both = 0
        self.transferred = False
        self.failed = False
        for i, arm in enumerate(ctrl.arms):
            body = arm.view.link_paths[0]
            indices = []
            for j, side in enumerate(("Left","Right")):
                name = f"/World/{('Left','Right')[i]}Arm/AG105_{side}Pad"
                paths[name] = (i,j)
                indices.append(body.index(name))
            self.pads.append(indices)

        def contact(headers, data):
            for h in headers:
                if not h.num_contact_data:
                    continue
                actors = {str(PhysicsSchemaTools.intToSdfPath(v)) for v in (h.actor0,h.actor1)}
                for pad in actors.intersection(paths):
                    idx = paths[pad]
                    targets = LINKS[2*idx[0]:2*idx[0]+2] if ctrl.plush else (TOY,)
                    if actors.isdisjoint(targets):
                        continue
                    start = h.contact_data_offset
                    impulse = sum((np.asarray(data[k].impulse) for k in range(
                        start, start+h.num_contact_data)), np.zeros(3))
                    self.impulses[idx] += impulse
                    if np.linalg.norm(impulse) / ctrl.physics_dt > .1:
                        self.counts[idx] += 1
                        self.seen[idx] = self.time
        self.events = omni.physx.get_physx_simulation_interface().subscribe_contact_report_events(contact)

    def compression(self):
        return self.filling.get_dof_positions()[0,self.indices] * np.array([1.,-1.,1.,-1.])

    def observation(self):
        obj = self.toy.get_transforms()[0].copy()
        tips = [arm.view.get_link_transforms()[0,self.pads[i],:3] for i,arm in enumerate(self.ctrl.arms)]
        return obj, np.array([p.mean(axis=0) for p in tips]), np.array([np.linalg.norm(p[0]-p[1])-.015 for p in tips])

    def step(self, dt):
        if self.failed:
            return
        self.impulses.fill(0.)
        self.time = (self.ctrl.physics_steps + 1) * dt
        t = self.time
        touch = self.time - self.seen < .065
        if 14.4 < t < 15.75 and touch.all():
            self.both += 1
        if t >= 15.75 and not self.transferred:
            obj = self.toy.get_transforms()[0]
            if touch[1].all() and self.both * dt >= .05 and obj[2] > .9:
                self.transferred = True
            else:
                self.failed = True
                self.phase = "Grip not confirmed"
                print("HANDOFF_BLOCKED", self.counts, self.seen, self.both, obj, flush=True)
                return
        self.ctrl.step(self.control_point)

    def control_point(self):
        angles, gaps, self.phase = plan(self.time, self.ctrl.plush)
        self.ctrl.goal[:] = angles
        return gaps


def test(ctrl, loop):
    loop.pick = pick = Handoff(ctrl)
    ctrl.mode = "pick"
    if ctrl.plush:
        import omni.physx
        from plush_check import PlushTrace
        trace = PlushTrace(pick)
        subscription = omni.physx.get_physx_interface().subscribe_physics_on_step_events(
            trace.record, pre_step=False, order=0)
    history = []
    lift_speeds = []
    for i in range(1620):
        loop.update()
        obj, pins, gap = pick.observation()
        history.append(obj)
        if 10. <= pick.time < 12.8:
            left = ctrl.arms[0]
            lift_speeds.append(np.rad2deg(left.view.get_dof_velocities()[0, left.index]))
        if i%30 == 29 or pick.failed:
            print("STEP", round(pick.time,2), pick.phase, "toy",obj[:3].round(4),"L",pins[0].round(3),"R",pins[1].round(3),"mm",(1000*gap).round(2),"qerr", round(np.max(abs(ctrl.actual-ctrl.goal)),2), "touch", (pick.time-pick.seen<.065).astype(int).flatten(),flush=True)
        if pick.failed:
            break
    print("CONTACTS", pick.counts, "shared", pick.both, "end",obj,flush=True)
    if lift_speeds:
        speed_delta = np.diff(lift_speeds, axis=0)
        y_error = max(abs(float(p[1])-Y) for p in history[600:855])
        print("LIFT_METRICS", "joint_dv_rms_deg_s", round(float(np.sqrt(np.mean(speed_delta**2))), 3),
              "peak_y_error_mm", round(1000*y_error, 3), flush=True)
    assert not pick.failed and pick.transferred
    assert min(p[2] for p in history[720:1210]) > .905
    assert np.linalg.norm(obj[:3]-[FINAL_X,Y,.8]) < .02 and abs(obj[6]) > .95
    assert min(gap)>.14
    if ctrl.plush:
        subscription = None
        trace.verify(CONTACT_WIDTH, (FINAL_X, Y, .8))
    print("HANDOFF_VERIFIED",flush=True)


class HandoffDisplay:
    def __init__(self, ctrl, recording=None):
        self.pick = Handoff(ctrl)
        ctrl.mode = "pick"
        self.recording = recording
        self.next_frame = 0
        self.jobs = []
        self.last_phase = ""
        self.last_height = 0.
        if recording:
            recording.mkdir(exist_ok=True)

    def close(self):
        self.pick.events = None

    def refresh(self):
        t = self.pick.time
        obj, _, gap = self.pick.observation()
        self.last_height = max(0., 1000*(float(obj[2])-.8))
        if self.last_phase != self.pick.phase:
            print("G6_TRANSFER", self.pick.phase, "position_mm", (obj[:3]*1000).round(2),
                  "width_mm", (gap*1000).round(2), "shared", self.pick.both, flush=True)
            self.last_phase = self.pick.phase
        if self.pick.failed:
            self.pick.ctrl.change("hold")
            return
        if self.recording and self.next_frame < 28*24 and t*24 >= self.next_frame:
            from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
            outfile = self.recording / f"{self.next_frame:04d}.png"
            self.jobs.append(capture_viewport_to_file(get_active_viewport(), file_path=str(outfile)))
            self.jobs = self.jobs[-20:]
            self.next_frame += 1
        if t >= 28.15:
            self.pick.ctrl.change("hold")
            print("G6_TRANSFER_DONE", obj, self.pick.counts, "shared", self.pick.both, flush=True)
