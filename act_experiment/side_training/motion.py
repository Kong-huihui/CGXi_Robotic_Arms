"""Side pick, two-arm handoff, then upright placement. Metres and degrees."""
import math as m
import numpy as np

STARTS=[(-162,-278),(-158,-265),(-148,-280),(-138,-268),(-134,-276)]
GOAL=(.205,-.272)
HZ=20
DURATION=34

def smooth(x):
    x=min(1.,max(0.,x))
    return x*x*(3-2*x)

def ik(side,x,y,h,tilt,width):
    r=m.radians(tilt)
    wrist=.3632603-.1133+.023+m.sqrt(.064**2+.058191**2-(width/2-.0085)**2)
    u=x+(.4000225 if side==0 else -.4000225)-wrist*m.sin(r)
    v=h-.600+wrist*m.cos(r)
    radial=m.sqrt(u*u+v*v-.1133**2)
    q1=m.atan2(v,u)+m.atan2(.1133,radial)
    f=.279-.1607-.099-y
    q3=m.acos((radial*radial+f*f-.425**2-.393**2)/(2*.425*.393))
    q2=-m.atan2(radial,f)-m.atan2(.393*m.sin(q3),.425+.393*m.cos(q3))
    return np.rad2deg([q1,q2,q3,-q2-q3,r-q1,0.])

def waypoint(start,t):
    def s(a,b): return smooth((t-a)/(b-a))
    x,y=start
    angle=40.
    attack=48.
    h=.172
    mx,my=0.,-.272
    # Nominal grasp centres on the head and the belly, local z = 151 and 87.5 mm.
    lx0=x-.058
    ly0=y-.003
    dx=.0635*m.cos(m.radians(angle))
    dz=.0635*m.sin(m.radians(angle))
    def travel(t0,t1,e=.15):
        u=max(0.,min(1.,(t-t0)/(t1-t0)))
        if u<e: return .5*u*u/e/(1-e)
        if u>1.-e: return 1.-.5*(1.-u)**2/e/(1.-e)
        return (u-.5*e)/(1.-e)
    a=travel(10.,16.9,.12)
    b=s(21.95,27.9)
    retract=s(21.6,23.9)
    lx=lx0+(mx-dx-lx0)*a-.115*retract
    ly=ly0+(my-.003-ly0)*a
    lh=.038+.170*(1-s(5.8,8.0))+(h+dz-.038)*a+.045*retract
    lt=attack-angle*a
    c=1.-s(16.8,18.95)
    # Compensate for the measured ~2 mm shift on release in the teacher only.
    rx=mx+.057*c+(GOAL[0]+.002-mx)*b+.144*s(31.15,33.6)
    ry=my+(GOAL[1]-my)*b
    rh=h+.036*c+(.217-h)*b-.1295*s(27.95,29.85)
    rt=-angle-(90-angle)*b
    # Keep the linkage clear of the filling on the approach.
    clearance=.017
    rx-=clearance*m.sin(m.radians(rt))
    rh+=clearance*m.cos(m.radians(rt))
    gl=.145-(.145-.032)*(s(8.1,9.7)-s(20.65,21.6))
    gr=.145-(.145-.068)*(s(19.15,20.35)-s(30.,31.05))
    lq=ik(0,lx,ly,lh,lt,.039)
    rq=ik(1,rx,ry,rh,rt,.0715)
    phase=next(label for end,label in [(6.,'Approach'),(8.1,'Lower'),(10.1,'Grip'),(16.9,'Lift and turn'),(19.1,'Meet'),(21.6,'Handoff'),(22.5,'Withdraw'),(27.65,'Carry and turn'),(30.,'Place'),(31.1,'Release'),(35.,'Retreat')] if t<end)
    return np.stack([lq,rq])*s(.35,5.95),np.array([gl,gr]),phase,np.array([[lx,ly,lh+.8],[rx,ry,rh+.8]])


if __name__=="__main__":
    for start in STARTS:
        q=np.stack([waypoint(np.array(start)/1000.,i/HZ)[0] for i in range(1+HZ*DURATION)])
        speed=np.max(np.abs(np.diff(q,axis=0))*HZ,axis=(0,2))
        assert np.isfinite(q).all() and speed.max()<38
        print("Maximum joint speeds in degrees/s",start,speed.round(2))
