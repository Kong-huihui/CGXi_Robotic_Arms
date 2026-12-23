import numpy as np
from task import ORIGIN,GOAL,TABLE,TARGET_RADIUS,RADIUS

def measure(c,pose,touch,final,gap,table_touch,hit,corners):
    xyz=np.vstack([pose,final]).astype(float)
    x,y,z,w=xyz[:,3:].T
    axis=np.column_stack((2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)))
    center=xyz[:,:3]+.093*axis
    delta=center[:,2]-center[0,2]
    lift=delta[:-1]>.09
    paired=touch.all(axis=2)
    both=np.flatnonzero(lift & paired.all(axis=1))
    left=np.flatnonzero(lift & paired[:,0] & ~paired[:,1])
    right=np.flatnonzero(lift & paired[:,1] & ~paired[:,0])
    handoff=bool(len(both)>=2 and len(left) and len(right) and left[0]<both[0]<both[-1]<right[-1])
    stationary=bool(len(pose)>12 and np.ptp(center[-11:],axis=0).max()<.002 and np.ptp(xyz[-11:,3:],axis=0).max()<.02)
    release=bool(gap.min()>.14 and not touch[-5:].any())
    d=float(np.linalg.norm(center[-1,:2]-GOAL))
    # Resting bodies may sleep. Keep the post-release contact record and verify final geometry.
    q=final[3:6].astype(float)
    world=corners+2*np.cross(q,np.cross(q,corners)+final[6]*corners)+center[-1]
    bottom=float(world[:,2].min()-TABLE)
    low=world[world[:,2]<=world[:,2].min()+.003]
    nearest=float(np.linalg.norm(low[:,:2]-GOAL,axis=1).min())
    contact=bool(table_touch[-85:].any())
    soles=world[np.isclose(corners[:,2],-.093,atol=1.e-6)]
    assert len(soles)==8
    foot_extent=float(np.linalg.norm(soles[:,:2]-GOAL,axis=1).max())
    foot_height=float(np.abs(soles[:,2]-TABLE).max())
    max_tilt=float(np.degrees(np.arccos(np.clip(axis[-11:,2].min(),-1.,1.))))
    standing=bool(max_tilt<=5. and foot_height<=.002)
    contained=bool(contact and foot_extent<=TARGET_RADIUS and d<=TARGET_RADIUS and abs(bottom)<.003)
    radius=float(np.linalg.norm(center[0,:2]-ORIGIN))
    shift=float(np.linalg.norm(center[0,:2]-[c.x,c.y]))
    success=bool(handoff and stationary and standing and release and contained and shift<.005 and hit==0 and radius<=RADIUS)
    return dict(success=success,steps=len(pose),lift_mm=round(float(delta.max())*1000,2),
                shared=len(both),handoff=handoff,release=release,stable=stationary,inside=contained,
                center_distance_mm=round(d*1000,2),final_center=center[-1].tolist(),
                start_center=center[0].tolist(),start_shift_mm=round(shift*1000,3),
                standing=standing,max_tilt_deg=round(max_tilt,4),foot_extent_mm=round(foot_extent*1000,3),
                foot_height_mm=round(foot_height*1000,4),table_support=contact,nearest_low_corner_mm=round(nearest*1000,3),bottom_mm=round(bottom*1000,3),
                radius_mm=round(radius*1000,4),pad_table_contacts=hit)


def tracking(state,action):
    # Feedback at t+2 follows the command sampled at t+1 then interpolated for one interval.
    q=state.reshape(-1,2,7)[:,:,:6].astype(float)
    u=action.reshape(-1,2,7)[:,:,:6].astype(float)
    deviation=np.abs(q[2:]-u[:-2]).max()
    speed=np.abs(np.diff(q,axis=0)).max()*20
    return dict(smooth=bool(speed<=40. and deviation<=1.),
                actual_peak_deg_s=round(float(speed),4),tracking_error_deg=round(float(deviation),4))
