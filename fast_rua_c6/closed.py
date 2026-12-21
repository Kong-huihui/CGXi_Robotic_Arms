"""RGB-conditioned execution in a single Isaac Sim session. No cabinet interfaces."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

import numpy as np
from PIL import Image

import geometry
import infer
import review
import simulator
import views

# In plan_table_batch the first carry target follows 656 samples. Pause above the
# pickup for one packet, leaving the original 20 Hz/240 Hz time base unchanged.
BEFORE = 496
LIFT = 656
REVIEW = 672
PARK = 2*REVIEW
NEXT_REVIEW = PARK + REVIEW
LIMIT = NEXT_REVIEW + 1232


def render_observation(obs, index, face):
    """Physics state enters the renderer only. The decision API receives two RGB arrays."""
    if not np.array_equal(obs["links"],views.cache[face]["links"][:-1]):
        raise ValueError("Wrong arm link ordering")
    pose = obs["plush"][index:index+1]
    mats = views.matrices(face, obs["arms"][index:index+1],pose,
                          obs["comp"][index:index+1],np.clip((pose[:,2]-.847)/.021,0,1))
    process = views.draw(face)
    raw = process.communicate(mats.tobytes())[0]
    if process.returncode:
        raise RuntimeError("Renderer failed")
    return np.frombuffer(raw,"u1").reshape(480,424,4)[:,:,:3].copy()


def split_path(plan):
    assert plan["simulation_only"] and plan["control_hz"]==20 and plan["physics_hz"]==240
    samples = plan["points"]
    assert samples[BEFORE]["phase"]=="grip" and samples[LIFT-1]["phase"]=="lift"
    assert samples[LIFT]["phase"]=="carry" and len(samples)<=1876
    values = np.array([[*s["joints_deg"],s["gap_mm"]] for s in samples])
    return values[:LIFT].copy(), values[LIFT:].copy()


def disturb(attempt, fault):
    """First attempt only. Change simulated jaw targets, never the object or observed images."""
    x = attempt.copy()
    if fault=="miss":
        # Lost close command: the jaw stays at the 120 mm pregrasp position.
        x[248:,6] = x[247,6]
    elif fault=="slip":
        # Loss of grip during upward motion, followed by a natural fall in PhysX.
        u = np.clip((np.arange(len(x))-558)/68,0.,1.)
        x[:,6] += (x[247,6]-x[:,6])*u**3*(10-15*u+6*u*u)
    elif fault!="none":
        raise ValueError(fault)
    return x


def reverse_to_park(lifted, *, high_return=False):
    # At full pregrasp opening, stay high. Blend to the above-object
    # approach pose, then reverse the approach. Use commanded gap only.
    if high_return and lifted[-1,6]>=lifted[247,6]-1e-6:
        u = np.linspace(0.,1.,81)[:,None]
        weight = u**3*(10-15*u+6*u*u)
        above = lifted[139]
        align = lifted[-1] + weight*(above-lifted[-1])
        return np.vstack([align[:-1],lifted[139::-1]])
    # Reverse joint samples at the original rate. If the jaws opened in the air
    # they stay open on the way back. A held object is lowered before opening.
    path = lifted[::-1].copy()
    path[:,6] = np.maximum.accumulate(path[:,6])
    return path


def replan(base, pixels, arm, agent):
    base.mkdir()
    for i,rgb in enumerate(pixels,1):
        Image.fromarray(rgb).save(base/f"rgb_{i}.png")
    np.save(base/"park.npy",arm)
    actions = infer.main(base,agent)
    geometry.localize(base,actions)
    geometry.compare_orientations(base)
    dest = base/"orientation"
    subprocess.run(["bash","fast_rua_c6/plan.sh",dest],cwd=simulator.ROOT,check=True)
    return json.loads((dest/"plans.json").read_text())


class AgentRun:
    def __init__(self, base, dest, agent):
        self.base, self.dest, self.agent = base,dest,agent
        layout = json.loads((base/"scenes/layout.json").read_text())
        self.cases = layout["cases"]
        self.validation = layout.get("validation",False)
        self.plans = json.loads((base/"orientation/plans.json").read_text())
        self.count = len(self.cases)
        assert self.count == (3 if self.validation else 2)*len(self.plans)
        self.rows = [dict(index=i, decisions=[]) for i in range(self.count)]
        self.last = {}
        self.active = []
        self.retry = []
        self.before = {}
        self.buffer = np.empty((self.count,LIMIT+16,7))
        self.buffer[:] = [*simulator.LAYOUT["initial_q_deg"],simulator.LAYOUT["initial_gap_mm"]]
        for i,c in enumerate(self.cases):
            self.start(i,0,self.plans[c["id"]-1],c["fault"])

    def enqueue(self, i, step, path):
        assert step+len(path)<=LIMIT
        self.buffer[i,step:step+len(path)] = path
        self.buffer[i,step+len(path):] = path[-1]

    def start(self, i, step, plan, fault):
        if "error" in plan:
            self.rows[i]["error"] = plan["error"]
            return
        prefix, suffix = split_path(plan)
        lifted = disturb(prefix, fault)
        # The first carry command cannot be sent before the agent's decision.
        self.enqueue(i,step,lifted)
        self.last[i] = lifted,suffix
        self.active.append(i)

    def image(self, i, obs):
        return render_observation(obs,i,self.cases[i]["face"])

    def choose(self, step, obs):
        follow = []
        for i in self.active:
            rgb = self.image(i,obs)
            file = self.dest/f"view_{i+1:02d}_{step}.png"
            # The unaided query is diagnostic only. Both queries are stateless.
            shadow = review.review(self.agent[1],self.before[i],rgb,file,assist=False)
            live = review.review(self.agent[1],self.before[i],rgb,file,assist=True,
                                 dual=self.validation)
            event = dict(step=step, image=file.name, unaided=shadow, applied=live)
            self.rows[i]["decisions"].append(event)
            choice = live["decision"]
            print("DECIDE",step,i+1,live["beam_up_px"],shadow["decision"],choice,flush=True)
            lifted,suffix = self.last[i]
            if choice=="place":
                # No new close command during a transfer. If the gripper stayed
                # open, it remains open until the planned release has caught up.
                suffix[:,6] = np.maximum(suffix[:,6],lifted[-1,6])
                self.enqueue(i,step,suffix)
            elif choice=="regrasp":
                self.enqueue(i,step,reverse_to_park(lifted,high_return=self.validation))
                if step==REVIEW:
                    follow.append(i)
                else:
                    self.rows[i]["error"] = "retry budget exhausted"
            else:
                self.rows[i]["error"] = "invalid action"
            self.save()
        self.active = []
        self.retry = follow

    def save(self):
        (self.dest/"events.json").write_text(json.dumps(self.rows,indent=2))

    def __call__(self,step,obs):
        if step==0:
            simulator.match_start(self.base/"start.npz",obs)
        if step in (BEFORE,PARK+BEFORE):
            self.before = {i:self.image(i,obs) for i in self.active}
        elif step in (REVIEW,NEXT_REVIEW):
            self.choose(step,obs)
        elif step==PARK and self.retry:
            ids = self.retry
            print("RETURNED FOR NEW OBSERVATION",ids,flush=True)
            pixels = [self.image(i,obs) for i in ids]
            replans = replan(self.dest/"retry",pixels,obs["arms"][ids[0]],self.agent)
            assert len(ids)==len(replans)
            for j,(i,plan) in enumerate(zip(ids,replans),1):
                self.rows[i]["retry_id"] = j
                self.start(i,step,plan,"none")
            self.save()
        return self.buffer[:,step:step+16]


def run(base):
    dest = base/"control"
    dest.mkdir()
    agent = infer.load_agent()
    policy = AgentRun(base,dest,agent)
    policy.save()
    tic = time.monotonic()
    folder = simulator.stream(dest,base/"scenes/closed_loop.py",LIMIT,policy.count,policy)
    for name in ("results.npz","contacts.json"):
        shutil.copyfile(folder/name,dest/name)
    policy.save()
    print("SAVED",dest,"elapsed",round(time.monotonic()-tic,2),flush=True)


if __name__=="__main__":
    run(Path(sys.argv[1]).resolve())
