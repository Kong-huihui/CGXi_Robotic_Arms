"""Position-only PICO endpoint solver for the network-isolated simulator."""
from pathlib import Path
import numpy as np
from scipy.optimize import minimize

from pico_settings import Settings
from sim_ros2.pico_motion import BASIS, Motion, free_ik


class EndpointMotion(Motion):
    # Same measured table axes as the PICO panel. Camera motion never changes them.

    def __init__(self, *args):
        super().__init__(*args)
        path = Path(__file__).resolve().parents[1]/'.isaacsim-local/pico-c6/panel-settings.json'
        self.settings = Settings.load(path)
        self.axes = BASIS
        if self.settings.table_aligned:
            f, r = np.radians(self.settings.table_axes_deg)
            calibrated = np.array([[np.cos(r),np.sin(f),0.],
                                   [-np.sin(r),np.cos(f),0.],[0.,0.,1.]])
            self.axes = np.linalg.solve(calibrated,BASIS)
        self.gain = .50
        self.target = None

    def grip(self, i, pose, sent, heading=0.):
        super().grip(i, pose, sent, heading)
        self.seed = sent.copy()
        self.target = self.anchors[i][1].copy()
        self.solution = self.seed.copy()

    def release(self, i):
        super().release(i)
        self.target = None

    def solve_endpoint(self, target):
        # Minimise the largest joint change with respect to the clutch frame.
        # Use the previous solution only as a warm start for the new target.
        start = self.seed
        if np.linalg.norm(target-self.target) < 1e-7:
            return self.solution.copy()
        seed = self.solution.copy()
        steps = max(1, int(np.ceil(np.linalg.norm(target-self.target)/.02)))
        for p in np.linspace(self.target, target, steps+1)[1:]:
            seed, _ = free_ik(self,seed,p)

        def err(x):
            return (self.tool(0,x[:6])[0]-target)*1000

        def jac(x):
            p,_,links = self.tool(0,x[:6])
            j = links[:6] @ self.guard.pre[0,1:7]
            return np.column_stack((np.cross(j[:,:3,2],p-j[:,:3,3]).T*(np.pi/180*1000),np.zeros(3)))

        # Two linear inequalities per joint avoid a kink in abs(q - start).
        A = np.column_stack((np.vstack((np.eye(6),-np.eye(6))),np.ones(12)))
        b = A[:,:6] @ start
        result = minimize(lambda x:x[6]+.0001*np.sum((x[:6]-start)**2),
                          np.r_[seed,max(abs(seed-start))],method='SLSQP',
                          jac=lambda x:np.r_[.0002*(x[:6]-start),1.],
                          bounds=[*self.limits[0],(0,360)],
                          constraints=[dict(type='eq',fun=err,jac=jac),
                                       dict(type='ineq',fun=lambda x:A@x-b,jac=lambda x:A)],
                          options={'ftol':1e-6,'maxiter':60})
        if not result.success or not np.isfinite(result.x).all() or np.linalg.norm(err(result.x))>.01:
            raise ValueError('Endpoint IK failed: '+result.message)
        self.target = target.copy()
        self.solution = result.x[:6].copy()
        return self.solution.copy()

    def plan(self, i, pose, previous, speed, dt):
        ref, origin, _, _ = self.anchors[i]
        shift = self.axes @ np.subtract(pose[:3],ref[:3])
        requested = self.solve_endpoint(origin+self.gain*shift)
        delta = requested-previous
        # Synchronize all axes using only the articulation's velocity limits.
        ratio = max(1.,float(np.max(abs(delta)/(speed*dt))))
        return requested, previous+delta/ratio
