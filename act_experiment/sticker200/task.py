"""Bench coordinates in metres and joint targets in degrees."""
import math
from dataclasses import dataclass
from pathlib import Path
import sys
import numpy as np
ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT.parent.parent),str(ROOT.parent/"side_training")]
import motion

GOAL=(.205,-.272)
TABLE=.800
TARGET_RADIUS=.050
EDGE_TO_CENTER=.200
ORIGIN=(GOAL[0]-TARGET_RADIUS-EDGE_TO_CENTER,GOAL[1])
RADIUS=.100
HZ=20
INSTRUCTION="左臂抓起黄色毛绒玩偶，递给右臂，右臂将玩偶直立放在蓝色圆形贴纸上，松爪后保持站立，面向不限。"
KINDS=("standing","left_side","right_side","face_up","face_down","crown_right")

@dataclass(frozen=True)
class Case:
    idx:int
    kind:str
    x:float
    y:float
    yaw:float=0.
    trial:int=0

    def angles(self):
        # Horizontal poses point the crown to the left. Roll the toy about its own long axis.
        if self.kind=="standing": return [0.,0.,self.yaw]
        a,b,d={"left_side":(0,-90,0),"right_side":(0,90,180),"face_up":(-90,0,90),"face_down":(90,0,-90),"crown_right":(180,-90,0)}[self.kind]
        return [a,b,d+self.yaw]

    def pose(self):
        return [self.x*1000,self.y*1000,0.,*self.angles()]

def standing(c,t):
    from handoff import solve,ramp,plan,CONTACT_WIDTH
    angle=(c.yaw+90)%180-90
    # Keep the two orientations of the symmetric grasp; the toy may face either way on release.
    twist=angle*(1-ramp(t,10.1,13.7))
    x,y=c.x,c.y
    h=.133
    a,b=ramp(t,10.9,13.7),ramp(t,18.6,21.2)
    lx=x-x*a-.14*ramp(t,18.4,20.7)
    ly=y+(-.272-y)*a
    lh=h*(1.-ramp(t,5.85,7.55)+ramp(t,9.85,11.90))+.065*ramp(t,17.9,19.1)
    rx=.011+.154*(1.-ramp(t,13.7,15.15))+GOAL[0]*b+.15*ramp(t,25.1,26.9)
    rh=h-.113*ramp(t,21.2,23.45)+.113*ramp(t,24.65,25.85)
    _, gaps, phase=plan(t if t<10.9 else max(10.9,t-.9),plush=True)
    width=np.minimum(gaps,CONTACT_WIDTH)
    q=np.stack([solve(0,lx,lh,width[0],ly),solve(1,rx,rh,width[1],-.272)])
    q[0,5]-=twist
    q*=ramp(t,.4,5.65)
    q[0,5]=(90.-twist)*ramp(t,.1,7.3)
    return q,gaps,phase

def lying(c,t):
    def s(a,b): return motion.smooth((t-a)/(b-a))
    x,y=c.x,c.y
    facing=c.kind in ("face_up","face_down")
    up=c.kind=="face_up"
    offset={"left_side":-.003,"right_side":.003,"face_up":0.,"face_down":0.,"crown_right":.003}[c.kind]
    grasp=(.043+(.003 if up else -.003)) if facing else .038
    def travel(t0,t1,e=.15):
        u=max(0.,min(1.,(t-t0)/(t1-t0)))
        if u<e: return .5*u*u/e/(1-e)
        if u>1.-e: return 1.-.5*(1.-u)**2/e/(1.-e)
        return (u-.5*e)/(1.-e)
    a=travel(10.,16.9,.12)
    b=s(21.95,27.9)
    angle=40.
    h=.172
    dx=.0635*math.cos(math.radians(angle))
    dz=.0635*math.sin(math.radians(angle))
    lx=(x-.058)*(1-a)-dx*a-.115*s(21.6,23.9)
    ly=y+offset+(-.272-y)*a
    lh=grasp+.170*(1-s(5.8,8.0))+(h+dz-grasp)*a+.045*s(21.6,23.9)
    lt=48-angle*a
    cc=1.-s(16.8,18.95)
    rx=.057*cc+(GOAL[0]+.002)*b+.144*s(31.15,33.6)
    rh=h+.036*cc+(.217-h)*b-.106*s(27.95,29.85)+.106*s(31.,32.4)
    rt=-angle-(90-angle)*b
    if c.kind=="crown_right":
        # Correct the sag of this inverted grasp after the wrist roll finishes.
        straighten=s(28.4,29.8)-s(31.2,32.8)
        rt-=6.*straighten
        rx-=.0025*b
        rh-=.010*straighten
    clearance=.017
    rx-=clearance*math.sin(math.radians(rt))
    rh+=clearance*math.cos(math.radians(rt))
    gl=.145-(.145-(.034 if facing else .032))*(s(8.1,9.7)-s(20.65,21.6))
    gr=.145-(.145-.068)*(s(19.15,20.35)-s(30.,31.05))
    lq=motion.ik(0,lx,ly,lh,lt,.039)
    rq=motion.ik(1,rx,-.272,rh,rt,.076 if facing else .0715)
    if c.kind=="crown_right":
        # A feet-first handoff needs half a turn around the receiving wrist.
        # Spin only after the first arm clears, well above the worktop.
        # Pre-roll the empty wrist at clearance. The jaw pair is symmetric, so
        # the half-turn after handoff ends with the wrist camera above the table.
        rq[5]=-180.*travel(6.05,13.2,.22)+180.*travel(22.25,28.5,.18)
    phase=next(label for end,label in [(6.,'Approach'),(8.1,'Lower'),(10.1,'Grip'),(16.9,'Lift and turn'),(19.1,'Meet'),(21.6,'Handoff'),(22.5,'Withdraw'),(27.65,'Carry and turn'),(30.,'Place'),(31.1,'Release'),(35.,'Retreat')] if t<end)
    return np.stack([lq,rq])*s(.35,5.95),np.array([gl,gr]),phase

def trajectory(c):
    fn=standing if c.kind=="standing" else lying
    n=560 if c.kind=="standing" else 680
    q,gaps,phases=zip(*(fn(c,(i+1)/20) for i in range(n)))
    q=np.array(q)
    if np.abs(q[:,:,2]).max()>164.5: raise ValueError("joint 3 limit")
    speed=np.max(np.abs(np.diff(q,axis=0)))*20
    if speed>38.1:
        # Stretch fast portions of the path, including both grips, on a shared time axis.
        speed=np.abs(np.diff(q,axis=0)).max(axis=(1,2))*HZ
        duration=np.maximum(1.,speed/36.)
        smooth=np.convolve(np.pad(duration,5,mode='edge'),np.ones(11)/11,mode='valid')
        source=np.r_[0.,np.cumsum(np.maximum(duration,smooth))]
        dest=np.arange(math.ceil(source[-1])+1)
        def retime(values):
            flat=np.asarray(values).reshape(n,-1)
            return np.stack([np.interp(dest,source,a) for a in flat.T],axis=1)
        gaps=retime(gaps)
        q=retime(q).reshape(-1,2,6)
        phases=np.asarray(phases)[np.minimum(np.searchsorted(source,dest),n-1)]
        assert np.abs(np.diff(q,axis=0)).max()*HZ<=36.0001
    return q,np.array(gaps),np.array(phases)

# Each block contains four upright poses, five lying poses, and one rotating extra.
def group(i):
    block, slot=divmod(i,10)
    return KINDS[0 if slot<4 else slot-3 if slot<9 else 1+block%5]

def split(i):
    group_ids=[j for j in range(200) if group(j)==group(i)]
    k=group_ids.index(i)
    return 'validation' if k in (range(4,80,10) if group(i)==KINDS[0] else
                 ([3,12,20] if group(i) in KINDS[1:3] else [6,17])) else 'train'

def candidate(i,t):
    kind=group(i)
    ids=[j for j in range(200) if group(j)==kind]
    k=ids.index(i)
    rng=np.random.default_rng(34591+KINDS.index(kind))
    ring=int(rng.permutation(len(ids))[k])
    r=RADIUS*math.sqrt((ring+.5)/len(ids))
    if ring==len(ids)-1: r=RADIUS-.00002
    angle=math.radians((k*137.50776+KINDS.index(kind)*62+t*137.50776)%360)
    if t>=14: r*=.85**(1+(t-14)//10)
    x,y=ORIGIN[0]+r*math.cos(angle),ORIGIN[1]+r*math.sin(angle)
    upright=kind==KINDS[0]
    if math.hypot(x-GOAL[0],y-GOAL[1])<TARGET_RADIUS+(.050 if upright else .101): return None
    yaw=(k*31.5+180)%360-180 if upright else (0.,1.5,-1.5,.75,-.75)[k%5]
    if (kind=="crown_right" and t>=1) or (not upright and t>=14): yaw=0.
    return Case(i,kind,x,y,yaw,t)
