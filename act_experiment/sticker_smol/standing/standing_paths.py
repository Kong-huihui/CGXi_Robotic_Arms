"""Stand-only IK experiment. Lengths in m internally, jaw inputs and logs in mm."""
import numpy as np
import plan

def point(w,q,gap):
    frames=plan.fk(w,q,gap*.001)
    return .5*(frames[9,:3,3]+frames[11,:3,3])+.023*frames[6,:3,2]

def head(pose):
    return pose[:3]+plan.Rotation.from_quat(pose[3:]).apply([0.,-.003,.151])

def at(w,q,goal,gap):
    flange=plan.fk(w,q,gap*.001)[6]
    shift=goal-point(w,q,gap)
    ans=plan.solve(w,q,flange[:3,3]+shift,flange[:3,:3])
    assert np.linalg.norm(point(w,ans,gap)-goal)<.000005
    return np.r_[ans,gap]

def ramp(a,b,n):
    diff=abs(b-a)
    n=max(n,int(np.ceil(max(diff[:6].max()/1.75,diff[6]/7.)*1.55)))
    u=np.arange(1,n+1)[:,None]/n
    return a+(b-a)*u*u*(3.-2.*u)

def approach(w,c,spec):
    expert=plan.teacher(w,c,c['lean'])
    assert expert.shape==(301,7)
    offset=np.array(spec['target_mm'])*.001
    anchor=point(w,expert[72,:6],44.)
    dest=at(w,expert[72,:6],anchor+offset,spec['target_gap_mm'])
    # All motion leading to a prescribed error is excluded from training.
    if spec['scenario']=='early':
        pre=at(w,expert[72,:6],anchor+offset,145.)
        a=np.vstack([expert[:41],ramp(expert[40],pre,23),ramp(pre,dest,24)])
    else:
        a=np.vstack([expert[:41],ramp(expert[40],dest,39)])
    return np.vstack([a,np.tile(dest,(spec['hold_steps'],1))])

def recover(w,c,spec,ctrl,obs):
    pose=obs[1]
    h=head(pose)
    start=ctrl.buffered()[1].copy()
    start[6]*=1000
    s=obs[0][7:]
    actual=obs[4]+.023*plan.fk(w,s[:6],float(np.clip(s[6],.05,145))*.001)[6,:3,2]
    offset=(actual-h)*1000
    if np.linalg.norm(offset-spec['target_mm'])>1.0 or abs(s[6]-spec['target_gap_mm'])>1.5:
        raise ValueError(f'Unsettled intervention {offset} gap {s[6]}')
    if spec['scenario']=='early' and s[6]>=44:raise ValueError('Expected closed empty jaw')
    if np.linalg.norm(h[:2]-[c['x']+.003,c['y']])>.001:raise ValueError('Head moved')
    ref=plan.teacher(w,dict(c,x=float(h[0]-.003),y=float(h[1])),c['lean'])
    if spec['scenario']=='early':
        # Reopen in free space, then descend.
        opened=at(w,ref[72,:6],h+np.array([0,0,.065]),145.)
        join=72
        correction=np.vstack([ramp(start,opened,23),ramp(opened,ref[join],25)])
    else:
        # Recover XY and height before narrowing to the final head width.
        join=85
        correction=ramp(start,ref[join],12 if spec['scenario']!='delay' else 7)
    suffix=np.vstack([correction,ref[join+1:]])
    return suffix,dict(actual_offset_mm=offset.tolist(),gap_at_takeover=float(s[6]),
        bridge=len(correction),join=join,head=h.tolist(),pending=start.tolist())

