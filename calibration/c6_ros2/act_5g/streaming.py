"""A single LeRobot ensemble update per arm action, even across AG-105 writes."""
import json
import time

import numpy as np

from temporal import CHUNK, Endpoint
from pico_guard import PERIOD, require
from sim_ros2.pico_input import STALE_NS


class Stream:
    def __init__(self, ipc, runid, log, dry=None):
        self.ipc = ipc
        self.runid = runid
        self.log = log
        self.dry = dry
        self.plan = Endpoint()
        self.frames = [-1, -1]
        self.step = -1

    def _predict(self, step, obs, received, cancelled, policy_ok):
        if self.dry is not None:
            # Offline preview: all windows agree wherever they overlap.
            window = self.dry[step:step+CHUNK]
            return dict(actions=window+[window[-1]]*(CHUNK-len(window)),
                        action=window[0], remaining=len(self.dry)-step)
        require(not any((self.ipc/p).exists() for p in ("request", "response")), "IPC busy")
        tmp = self.ipc / "request.tmp"
        tmp.write_text(json.dumps(obs, allow_nan=False))
        tmp.replace(self.ipc / "request")
        path = self.ipc / "response"
        while not path.exists():
            cancelled()
            policy_ok()
            require(time.monotonic()-received < .100, "late policy reply")
            time.sleep(.0005)
        reply = json.loads(path.read_text())
        path.unlink()
        require(reply["token"] == obs["token"] and reply["epoch"] == 109, "incorrect policy reply")
        now = time.monotonic()
        require(received <= reply["done"] <= now and reply["done"]-received < .100,
                "late policy reply")
        require(len(reply["received"]) == len(reply["t"]) == 2 and
                all(0 <= now-ts < STALE_NS*1e-9 for ts in reply["t"]+reply["received"]), "stale RGB")
        require(all(b > a for a,b in zip(self.frames,reply["frames"],strict=True)),
                "reused camera observation")
        self.frames = reply["frames"]
        return reply

    def sample(self, step, row, guard, cancelled, policy_ok):
        require(self.step <= step <= self.step+1 and 0 <= step < self.plan.stop,
                "invalid ACT index")
        if step != self.step:
            obs = dict(token=f"{self.runid}-{step}", state=[*guard.actual[0, :6], guard.width],
                       after_frames=self.frames)
            reply = self._predict(step, obs, row["received"], cancelled, policy_ok)
            self.log.write(json.dumps(dict(obs=obs, reply=reply, applied_at=step),
                                      allow_nan=False)+"\n")
            raw = np.array(reply["actions"], dtype=float)
            action = np.array(reply["action"], dtype=float)
            require(raw.shape == (CHUNK,7) and action.shape == (7,) and
                    np.isfinite(raw).all() and np.isfinite(action).all(), "invalid ACT output")
            guard.limits(raw[:, :6])
            guard.limits(action[:6])
            require(np.all(abs(np.diff(raw[:, :6], axis=0)) <= guard.joint_rate*PERIOD),
                    "command above joint rate")
            if step == 0:
                require(np.array_equal(action, raw[0]), "ensemble not reset")
                require(np.all(abs(action[:6]-guard.last_goal[0,:6]) <= guard.joint_rate*PERIOD),
                        "command above joint rate")
                raw[:, 6] = raw[:, 6].clip(.05, 145.)
                self.preview = raw
            self.plan.observe(step, reply["remaining"])
            action[6] = action[6].clip(.05, 145.)
            self.step, self.action = step, action
            row["inference_ms"] = reply.get("latency_ms")
        row.update(predicted_end=self.plan.predicted_end, ensemble_count=min(CHUNK, step+1))
        return self.action
