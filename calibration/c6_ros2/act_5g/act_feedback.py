"""ACT to C6 transport. No object pose, task phase, planner or goal region."""
import numpy as np

from pico_guard import AT_TARGET_COUNTS, PERIOD, Guard, Request, require


class Trial(Guard):
    closed_at = None
    rate_fault = None

    def feedback(self, row, *, running, stopping=False):
        self.late_contact = False
        self.sample_time = row.get("tool_end", row["received"])
        self.scan = self.status["bus"]["scan_ms"] / 1000
        pending = self.jaw_since is not None
        active = running and not stopping and self.grasp and not self.opening
        if pending or not active:
            self.closed_at = None
        # ACT evaluation keeps running through gripper reports.  The cabinet
        # still has its own hard safety and transport checks.  Temporarily
        # allow the base feedback validator to accept the AG-105's latched
        # state 3, then let jaw_feedback record the observed state below.
        recovery = self.manual_recovery
        self.manual_recovery = True
        try:
            settled = super().feedback(row, running=running, stopping=stopping)
        finally:
            self.manual_recovery = recovery
        # Only the first arrival following an acknowledged close starts the
        # clock. Repeated position samples must never extend this interval.
        if active and pending and self.jaw_since is None and self.held_at is None:
            self.closed_at = self.sample_time
        # The controller scans the AG-105 more slowly than arm packets.
        # A status-1 sample inside tolerance can precede the final encoder
        # update. Track the time of the first such reading, not duplicate ticks.
        key=(self.command_reg,self.jaw)
        if self.jaw_since is not None or self.held_at is not None or self.jaw==self.command_reg:
            self.near=None
        elif getattr(self,"near",None)!=key:
            self.near=key
            self.near_end=self.sample_time
        self.new_scan=(self.near is None or
                       row.get("tool_start",row["received"])-self.near_end>=self.scan)
        return settled

    def jaw_feedback(self, state, reg):
        # A position update and the contact bit can arrive in different
        # RS485 scans. The command echo was verified by Guard.feedback.
        if (state == 2 and self.closed_at is not None and
                0 <= self.sample_time - self.closed_at <= 2 * self.scan and
                reg == self.jaw == self.command_reg):
            self.held_at = reg
            self.closed_at = self.release_epoch = None
            self.late_contact = True
            return
        # Gripper state is an observation for ACT, not a task-level stop
        # condition. Keep the measured jaw position and allow the next model
        # action to decide whether to close, hold, or open.
        pending = self.jaw_since is not None
        if state == 3:
            if pending:
                direction = 1 if self.opening else -1
                require((reg-self.jaw)*direction >= -1, "unexpected jaw reversal")
            self.dropped = True
            self.held_at = None
            self.release_transition = False
            # A drop report does not acknowledge a pending position command.
            # Keep the write outstanding until motion feedback confirms it.
            return
        if state == 2:
            if pending and not self.opening and self.held_at is None:
                require(self.command_reg <= reg <= self.jaw+1, "unexpected jaw reversal")
            self.dropped = False
            self.held_at = reg
            if not self.opening:
                self.release_epoch = self.jaw_since = None
            return
        if self.held_at is not None:
            self.held_at = None
            if pending and self.opening and state == 0:
                self.release_transition = True
                return
        if pending:
            if self.release_transition:
                if state == 0 and reg == self.jaw:
                    return
                self.release_transition = False
                if state == 0 and reg < self.jaw:
                    return
            direction = 1 if self.opening else -1
            require((reg-self.jaw)*direction >= -1, "unexpected jaw reversal")
            if state == 1 and abs(reg-self.command_reg) <= AT_TARGET_COUNTS:
                self.jaw_since = None
        self.release_transition = False

    def plan_point(self,kind,q,reg):
        require(self.submitted is None and self.candidate is None,'unsettled command')
        self.limits(q)
        for name, prev in (("measured", self.actual), ("last_goal", self.last_goal)):
            delta = abs(q-prev[0,:6])
            limit = self.joint_rate*PERIOD
            if not np.all(delta <= limit):
                self.rate_fault = dict(reference=name, target_deg=np.asarray(q).tolist(),
                                       last_goal_deg=self.last_goal[0,:6].tolist(),
                                       delta_deg=delta.tolist(), limit_deg=limit.tolist(),
                                       axes=(np.flatnonzero(delta > limit)+1).tolist())
                require(False, "joint rate")
        cmd=Request(kind,tuple(q),reg)
        pt=cmd.point(self.curve)
        for model in self.models:
            model.segment(self.actual,pt,'measured to prediction')
            model.segment(self.last_goal,pt,'prior to prediction')
        self.candidate=(cmd,self.seq)
        return cmd

    def claim(self,cmd):
        proof,self.candidate=self.candidate,None
        require(proof and proof[0] is cmd and proof[1]==self.seq and self.submitted is None,'stale request')
        self.submitted=proof

    def arm(self,q=None):
        return self.plan_point('arm',self.last_goal[0,:6] if q is None else q,
                               self.jaw if self.held_at is not None else self.command_reg)

    def target(self,a,d):
        goal=self.curve.register(float(a[6]))
        # Contact leaves the AG-105 in force hold. Do not re-trigger a
        # squeeze against the load. Release comes only from ACT's gap.
        if self.held_at is not None and goal <= self.jaw + AT_TARGET_COUNTS:
            return self.arm(a[:6])
        # C6 permits one write per cycle. Do not advance the interpolated
        # arm samples on a jaw write or send a second write before feedback.
        if (self.jaw_since is None and not self.just_jaw and d.cached_at is None
                and abs(goal-self.command_reg)>AT_TARGET_COUNTS):
            if (not self.new_scan and
                    (goal-self.jaw)*(self.command_reg-self.jaw)<0):
                # Keep both the arm point and model index until the previous
                # motion reaches its exact target or a new scan confirms rest.
                return None
            return self.plan_point('jaw',self.last_goal[0,:6],goal)
        return self.arm(a[:6])
