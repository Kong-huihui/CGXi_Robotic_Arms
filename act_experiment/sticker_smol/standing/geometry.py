"""Offline only. Same head and fingertip conventions as the calibrated IK planner."""
import numpy as np
from design import ROOT,read
CAL=ROOT.parents[1]/'calibration'
BASE=np.array(read(CAL/'results/plate540/base_to_world_mm.json'))[:3,:3]
DH=np.array(read(CAL/'poses/P6.json')['dh']).reshape(5,6).T

def rot(axis,degrees):
    angle=np.deg2rad(degrees)
    c,s=np.cos(angle),np.sin(angle)
    i,j=(axis+1)%3,(axis+2)%3
    r=np.eye(3)
    r[i,i]=r[j,j]=c
    r[i,j]=-s
    r[j,i]=s
    return r

def relative(q,tips,pose):
    r=BASE.copy()
    for qi,(alpha,_,_,theta,beta) in zip(q[:6],DH):
        r=r@rot(1,beta)@rot(0,alpha)@rot(2,theta+qi)
    v=pose[3:6].astype(float)
    offset=np.array([0.,-3.,151.])
    head=1000*pose[:3]+offset+2*np.cross(v,np.cross(v,offset)+pose[6]*offset)
    return 1000*tips+23*r[:,2]-head

def diagnose(folder,standing):
    with np.load(folder/'rollout.npz') as z:
        s=z['state'][:,7:]
        ix=np.flatnonzero(s[:,6]<=45.)
        touch=z['touch'][:,1].all(1)
        result=dict(min_gap_mm=round(float(s[:,6].min()),2),both_frames=int(touch.sum()),
                    closed_at=None,xy_mm=None,z_mm=None)
        if standing:
            # Compare the same absolute control tick before and after replanning.
            # Exclude predictions past the end of the actual rollout.
            target=z['target'][:,6]
            forecasts=z['raw'][:,:,6]
            due=np.arange(len(forecasts))[:,None]*10+np.arange(50)
            valid=due<len(target)
            if len(target):
                assert np.array_equal(forecasts[:,:10].reshape(-1)[:len(target)],target)
                result.update(forecast_min_mm=round(float(forecasts[valid].min()),2),
                              target_min_mm=round(float(target.min()),2),
                              forecast_only=bool(forecasts[valid].min()<=45<target.min()))
                # Track the first predicted closure in each chunk, including the
                # command actually selected for that time by the latest observation.
                timeline=[]
                for j,row in enumerate(forecasts):
                    where=np.flatnonzero((row<=45.) & valid[j])
                    if not len(where):continue
                    k=int(where[0])
                    t=int(due[j,k])
                    timeline.append(dict(observed_s=j/2,due_s=t/20,
                        forecast_mm=round(float(row[k]),2),target_mm=round(float(target[t]),2)))
                result['closure_timeline']=timeline
        if standing and len(ix):
            t=int(ix[0])
            e=relative(s[t],z['tips'][t],z['pose'][t])
            result.update(closed_at=t/20,xy_mm=round(float(np.linalg.norm(e[:2])),2),z_mm=round(float(e[2]),2))
        return result

