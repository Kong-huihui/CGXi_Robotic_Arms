"""Common measurements for collection and closed-loop testing."""
from pathlib import Path
import json
import numpy as np

ROOT=Path(__file__).resolve().parent

def summarize(task,poses,touch,final,gap):
    xyz=np.vstack((poses,final)).astype(float)
    x,y,z,w=xyz[:,3:].T
    center=xyz[:,:3]+.093*np.column_stack((2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)))
    side=task.episode>=20
    assert np.linalg.norm(center[0,:2]-task.start)<.001
    if side:
        assert abs(y[0]+2**-.5)<.02 and abs(center[0,2]-.838)<.002
    else:
        assert abs(w[0])>.99 and abs(center[0,2]-.893)<.002
    lift=center[:,2]-center[0,2]
    high=lift[:-1]>.09
    paired=touch.all(axis=2)
    both=np.flatnonzero(high & paired.all(axis=1))
    left=np.flatnonzero(high & paired[:,0] & ~paired[:,1])
    right=np.flatnonzero(high & paired[:,1] & ~paired[:,0])
    handoff=bool(len(both)>=2 and len(left) and len(right) and left[0]<both[0]<both[-1]<right[-1])
    error=float(np.linalg.norm(final[:3]-[*task.goal,.8])*1000)
    upright=bool(abs(final[6])>.95 and abs(final[2]-.8)<.001)
    release=bool(gap.min()>.14 and not touch[-1].any() and np.ptp(poses[-10:,:3],axis=0).max()<.001)
    return dict(episode=task.episode,start=list(task.start),goal=list(task.goal),side=side,
                initial_axis="left" if side else "up",steps=len(poses),fps=20,physics_hz=240,grip_percent=20,
                left_carry=bool(len(left)),right_carry=bool(len(right)),handoff=handoff,
                shared_steps=len(both),joint_contact_s=(both/20).tolist(),
                max_lift_mm=round(float(lift.max())*1000,3),upright=upright,release=release,
                placement_error_mm=round(error,4),success=bool(handoff and release and upright and error<5))
