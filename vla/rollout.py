"""Replan every 20 samples from current cameras and recent measured state, in simulation only."""
import json
from pathlib import Path
import numpy as np
import torch

from handoff import Handoff
from g6_clearance import policy_point
from .collect import observed, STEPS
from .policy import HORIZON, load_policy

RUNS = Path(__file__).resolve().parent/"runs"


def get_model():
    torch.set_num_threads(2)
    return load_policy(RUNS/"tiny_vla"/"model.pt")


class PolicyDriver(Handoff):
    def __init__(self, ctrl):
        super().__init__(ctrl)
        ctrl.mode = "pick"
        self.command = None

    def step(self, dt):
        # Only advance the low-level servo. The expert's IK, phase clock
        # and right-grip trigger must never supply the policy's commands.
        self.time = (self.ctrl.physics_steps+1)*dt
        self.impulses.fill(0.)
        self.ctrl.step(self.control_point)

    def control_point(self):
        point = policy_point(self.command, self.ctrl.limits)
        self.ctrl.goal[:] = point[:, :6]
        return point[:, 6]


def run_policy(sim, loop, task, cameras, policy):
    if policy == "visual":
        from .visual_baseline import predict
        chunk = predict(task.episode)
        period, name = STEPS, "visual"
    else:
        period, name = HORIZON, "episode"
    loop.pick = driver = PolicyDriver(loop.ctrl)
    states, commands, objects, touches = [], [], [], []
    print("ROLLOUT_START",task.episode,flush=True)
    try:
        for i in range(STEPS):
            state,obj = observed(driver)
            states.append(state)
            objects.append(obj)
            touches.append(driver.time-driver.seen < .065)
            if policy != "visual" and i % period == 0:
                chunk = policy.predict(cameras.read(),task.instruction,np.asarray(states[-21:]))
            if i % period == 0:
                try:
                    if np.shape(chunk) != (period, 14):
                        raise ValueError("Unexpected policy block shape")
                    loop.ctrl.preview_policy(chunk)
                except Exception as exc:
                    loop.ctrl.block(exc)
                    raise
            driver.command = chunk[i%period]
            commands.append(driver.command)
            for _ in range(sim.RENDER_HZ//sim.CONTROL_HZ):
                loop.update()
            if i%100==0:
                print("ROLLOUT_STEP",task.episode,i,obj[:3].round(4),state[[6,13]].round(2),flush=True)
            # Stop a missed pickup or a fall. Object data is used only for scoring/termination.
            if (i==320 and max(x[2] for x in objects)<.89) or obj[2]<.72:
                break
        final, _, gap = driver.observation()
        z = np.array(objects)[:,2]
        both = np.all(touches,axis=-1)
        lift = (z>.89)
        left = np.any(lift & both[:,0] & ~both[:,1])
        shared = np.count_nonzero(lift & both.all(1))
        right = np.any(lift & both[:,1] & ~both[:,0])
        error = np.linalg.norm(final[:3]-[*task.goal,.8])*1000
        success = bool(left and shared>=2 and right and error<5 and abs(final[6])>.95 and gap.min()>.14)
        result = dict(episode=task.episode,steps=len(states),replan_steps=period,
                      max_lift_mm=round(float((z.max()-.8)*1000),2),left_carry=bool(left),
                      dual_contact_samples=int(shared),right_carry=bool(right),
                      final_error_mm=round(float(error),2),success=success)
        prefix = RUNS/"rollout"/f"{name}_{task.episode:02d}"
        np.savez_compressed(prefix.with_suffix(".npz"),state=states,prediction=commands,
                            pose=objects,touch=touches)
        prefix.with_suffix(".json").write_text(json.dumps(result,indent=2)+"\n")
        print("ROLLOUT_RESULT",result,flush=True)
    finally:
        driver.events = None
        loop.pick = None
