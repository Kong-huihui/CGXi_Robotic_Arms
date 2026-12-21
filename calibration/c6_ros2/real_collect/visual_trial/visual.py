"""One-run servo. Recompute the next Cartesian window from fresh sensing."""
from collections import deque
import json,time
import numpy as np
from scipy.spatial.transform import Rotation, Slerp
from sim_ros2.pico_motion import Motion
from sim_ros2.pico_right import midpoint,metal_tips
from sim_ros2.pico_input import STALE_NS
from pico_guard import require,PERIOD,Q_TOL

from schedule import Schedule, smooth

# Endpoints of approach, grasp, lift, transfer, release and return, plus two
# mid-transfer samples. These independent IK checks do not replace the sweep
# of each actual rolling window.
ANCHORS = (79, 133, 248, 292, 359, 459, 559, 613, 705, 759, 839, 919, 979)

def blend(x,y,t):
    return x+(y-x)*t

def register(regions,kind):
    # Local 2D displacement, not an absolute beam extrinsic calibration.
    # Only use mutually consistent, unobstructed regions of the original object.
    p=np.asarray(regions,dtype=float)
    visible=p[p[:,2]>.90,:2]
    require(len(visible)>=2,kind+' visual match lost')
    pair=np.linalg.norm(visible[:,None]-visible[None,:],axis=2)
    m=pair<=1.5
    require(m.sum(0).max()>=2,kind+' visual matches disagree')
    du,dv=np.median(visible[m[m.sum(0).argmax()]],axis=0) if len(visible)==2 else np.median(visible,axis=0)
    # Fixed rear view. u increases towards -X, v towards +Y.
    z,x,h=(.98,-.014,.493) if kind=='toy' else (1.03,.422,.540)
    dy=z*z*dv/(426.70*h)
    dx=-z*du/427.26-x*.829*dy/z
    return np.array([dx,dy,0.])

class Planner:
    def __init__(self,g,stage,plan,root):
        self.g,self.root=g,root
        self.model=g.models[0]
        self.tips=metal_tips(stage)
        self.seed=np.array(plan['initial_q_deg'])
        self.base=np.array(plan['pick_mm'])*.001
        self.goal=np.array(plan['drop_mm'])*.001
        self.online=plan.get('online', False)
        self.points=Schedule(g.curve) if self.online else plan['points']
        self.durations=[]
        self.offsets={}
        self.pivot=self.offset(self.points[0]['gap_mm']*.001)
        self.ik=Motion(self.model,g.motion.limits,self.seed,self.pivot)
        self.home,down,_=self.ik.tool(0,self.seed)
        yaw=Rotation.from_euler('z',plan['site']['edge_deg'],degrees=True)
        self.rot=yaw*Rotation.from_euler('y',-plan['site']['pitch'],degrees=True)*Rotation.from_matrix(np.diag([1.,-1.,-1.]))
        self.turn=Slerp([0.,1.],Rotation.concatenate([down,self.rot]))
        self.toy,self.paper=deque(maxlen=10),deque(maxlen=10)
        self.last=None
        self.count=[0,0]
        self.peak=np.zeros(2)
        self.maxage=self.maxsolve=0.
        self.n=0
        self.corrections=[np.zeros(3),np.zeros(3)]
        style=plan.get('variation',{})
        self.rise=np.array([0.,0.,.085+style.get('lift_mm',0)*.001])
        self.bow=style.get('bow_mm',0)*.001
    def offset(self,w):
        if w not in self.offsets:
            links=self.model.forward(self.model.angles(np.array([[*self.seed,w]])))[0]
            self.offsets[w]=np.linalg.solve(links[7],np.r_[midpoint(links,self.tips),1.])
        return self.offsets[w]
    @property
    def slip(self):
        return getattr(self.g,'slip',None)
    def observation(self,i,mode,fault):
        if mode in ('mock','test'):
            a=np.array([[0.,0.,1.]]*6)
            if fault=='shift':
                if i>=50:a[:3,:2]=[3.,-2.]
                if i>=400:a[3:,:2]=[-2.,1.]
            if fault=='blocked' and i>=60:a[:3,2]=0
            if fault=='lostwrist' and i>=70:raise_lost=True
            else:raise_lost=False
            if self.slip and i>=273 and fault!='slip-table':a[:3,1]=-3.
            return a,None if raise_lost else [450,210,135,12600,fault!='slip-empty']
        b,w=[json.loads((self.root/(k+'.live')).read_text()) for k in ('beam','right_wrist')]
        now=time.monotonic()
        for name,a in zip(('beam','wrist'),(b,w)):
            age=now-a['t']
            require(0<=age<STALE_NS*1e-9 and 0<=now-a['received']<STALE_NS*1e-9,f'{name} visual age {age:.4f}s, receipt age {now-a["received"]:.4f}s')
            self.maxage=max(self.maxage,age)
        seq=(b['seq'],w['seq'])
        if self.last is not None:
            require(all(a>=c for a,c in zip(seq,self.last)),'camera stream reset')
        if self.slip:
            if (min(b['t'],w['t'])<=self.slip.since or
                    self.last and any(x==y for x,y in zip(seq,self.last))):
                return None,None
        if self.last is not None and self.last[0]==seq[0]:return None,None
        self.last=seq
        return np.array(b['feature']),w['feature']
    def sense(self,i,mode,fault):
        if i>=464:return
        if self.slip:self.slip.visible=False
        a,w=self.observation(i,mode,fault)
        if a is None:return
        require(a.shape==(6,3) and np.isfinite(a).all(),'invalid vision input')
        if self.slip:
            require(w and w[3]>5000 and 290<w[0]<570 and w[2]<225 and w[4],
                    'no toy between fingers')
            # Compare exposed parts of the toy to the locked pick, independent
            # of the wrist. During lift they must have risen in the beam view.
            shift=register(a[:3],'toy')-self.corrections[0]
            require(i<273 or shift[1]<0,'toy remained on table')
            self.slip.visible=True
        for j,(queue,patches,name,end) in enumerate(((self.toy,a[:3],'toy',110),(self.paper,a[3:],'paper',464))):
            if i>=end:continue
            if j==0:
                # The largest orange component on the wrist must still overlap
                # the measured toy area; exclude the small rectangular tape.
                require(w is not None and w[3]>5000 and 290<w[0]<570 and w[2]<225,
                        'wrist target lost')
            d=register(patches,name)
            queue.append(d)
            self.count[j]+=1
            self.corrections[j]=np.mean(queue,axis=0)
            self.peak[j]=max(self.peak[j],np.linalg.norm(self.corrections[j]))
    def pose(self,i):
        pick,drop=self.base+self.corrections[0],self.goal+self.corrections[1]
        if getattr(self.g,'missed',False):drop=pick
        up,over=pick+self.rise,drop+self.rise
        if i<80:
            u=smooth(i,20,80)
            return blend(self.home,up,u),self.turn(u)
        if i<273:return blend(up,pick,smooth(i,80,134)),self.rot
        if i<360:
            dz=.015*smooth(i,273,293)+(self.rise[2]-.015)*smooth(i,313,360)
            return pick+[0.,0.,dz],self.rot
        if i<560:
            u=smooth(i,360,560)
            # One smooth offset over the whole carry. At each end both
            # derivatives vanish, and the release stays on the paper centre.
            return blend(up,over,u)+[0.,4*u*(1-u)*self.bow,0.],self.rot
        if i<706:return blend(over,drop,smooth(i,560,614)),self.rot
        if i<760:return blend(drop,over,smooth(i,706,760)),self.rot
        if i<920:return blend(over,up,smooth(i,760,920)),self.rot
        u=smooth(i,920,980)
        return blend(up,self.home,u),self.turn(1.-u)
    def target(self, k, q):
        p = self.points[k]
        xyz, att = self.pose(k)
        gap = p['gap_mm'] * .001
        tcp = xyz + att.apply((self.pivot - self.offset(gap))[:3])
        q = self.ik.solve(0, q, tcp, att)
        if k >= 980:
            require(max(abs(q-self.seed)) <= Q_TOL, 'return branch mismatch')
            q = self.seed.copy()
        self.g.limits(q)
        pt = np.array([[*q, gap]])
        if self.online:
            links = self.model.forward(self.model.angles(pt))[0]
            require(np.max(abs(midpoint(links, self.tips)-xyz)) <= 2e-6, 'rolling fingertip mismatch')
        return q, pt

    def check_anchors(self):
        q = self.seed.copy()
        for k in ANCHORS:
            q, pt = self.target(k, q)
            for model in self.g.models:
                model.segment(pt, pt, 'anchor '+self.points[k]['phase'])
        require(max(abs(q-self.seed)) <= Q_TOL, 'return branch mismatch')

    def solve(self,i,mode,fault):
        t=time.monotonic()
        self.sense(i,mode,fault)
        if (mode=='check' and not self.online) or i==len(self.points):return None
        g=self.g
        prev=g.last_goal
        q=g.actual[0,:6].copy()
        for k in range(i,min(i+3,len(self.points))):
            p=self.points[k]
            q,pt=self.target(k,q)
            require(np.all(abs(q-prev[0,:6])<=g.joint_rate*PERIOD),'rolling joint rate')
            for m in g.models:m.segment(prev,pt,'online '+p['phase'])
            if k==i:
                first=tuple(q)
                if not self.online and mode in ('mock','test') and fault!='shift':
                    require(np.max(abs(q-p['joints_deg']))<=Q_TOL,'nominal mismatch')
            prev=pt
        self.n+=1
        elapsed=time.monotonic()-t
        self.durations.append(elapsed)
        self.maxsolve=max(elapsed,self.maxsolve)
        return first

    def timing(self):
        ms = np.asarray(self.durations)*1000
        return dict(windows=len(ms), first_ms=float(ms[0]),
                    p50_ms=float(np.median(ms)), p99_ms=float(np.percentile(ms,99)),
                    max_ms=float(ms.max()), over_period=int(np.count_nonzero(ms > PERIOD*1000)))

    def summary(self):
        return dict(replans=self.n,updates=self.count,max_shift_mm=(1000*self.peak).round(3).tolist(),
                    locked_xy_mm=np.round(1000*np.array(self.corrections)[:,:2],3).tolist(),
                    oldest_image_ms=round(self.maxage*1000,2),max_solve_ms=round(self.maxsolve*1000,2))
