from pathlib import Path
import os,json,sys
import numpy as np
from pxr import Usd
from scipy.spatial.transform import Rotation as R,Slerp
from pico_guard import Guard,PERIOD
from sim_ros2.pico_motion import Motion
from sim_ros2.pico_right import midpoint,metal_tips
from c6_tcp import orientation
from g6_clearance import ClearanceError
j=Path(os.environ['J'])
ref,status,*_=json.loads((j/'status/state.json').read_text())
stage=Usd.Stage.Open('sim_ros2/flat_d455.usda')
g=Guard(stage,ref,status,grasp=True);m=g.models[0];tips=metal_tips(stage)
def offset(w):
 p=g.origin.copy();p[0,6]=w
 f=m.forward(m.angles(p))[0]
 return np.linalg.solve(f[7],np.r_[midpoint(f,tips),1.])
ik=Motion(m,g.motion.limits,g.origin[0,:6],offset(.080))
def gen(config,dest):
 q=g.origin[0,:6].copy();width=g.width*.001;prev=g.origin.copy()
 pose,rot,_=ik.tool(0,q)
 pts=[];sections=[]
 def add(a,w):
  nonlocal q,width,prev
  cur=np.array([[*a,w]])
  g.limits(a)
  assert np.all(np.abs(a-q)<g.joint_rate*PERIOD)
  for model in g.models:model.segment(prev,cur,'box path')
  q=a.copy();width=w;prev=cur;pts.append([*map(float,q),float(w*1000)])
 def grip(label,w):
  n=48;before=width
  for t in np.linspace(0,1,n+1)[1:]:
   add(q,before+(w-before)*min(1,t*2))
  sections.append(dict(name=label,end=len(pts),jaw=g.curve.register(w*1000)))
 def move(label,xy,z,pitch,vel=.1):
  nonlocal pose,rot
  xyz=np.array([*xy,z],float)/1000
  r=rot if pitch is None else orientation([pitch,0,0])
  n=max(20,int(np.ceil(1.875*20*max(np.linalg.norm(xyz-pose)/vel,(rot.inv()*r).magnitude()/.6))))
  curve=Slerp([0.,1.],R.concatenate([rot,r]))
  for t in np.arange(1,n+1)/n:
   s=t**3*(10-15*t+6*t*t)
   add(ik.solve(0,q,pose+(xyz-pose)*s,curve(s)),width)
  pose,rot=xyz,r
  for k in range(6):add(q,width)
  sections.append(dict(name=label,end=len(pts)))
 opened=.116
 if width<.1:
  if pose[2]<.98:move("rise",pose[:2]*1000,985,None,.045)
  grip("open",opened)
 for no,tx in enumerate(config['tx']):
  a=tx['xy'];b=config['tray'];z=tx['height'];p=tx['pitch'];h=tx['carry'];place=tx['release']
  move('approach',a,h,p)
  move('lower',a,z,p,.06)
  grip('close',.076)
  move('lift',a,h,p,.06)
  move('carry',b,h,p)
  move('place',b,place,p,.05)
  grip('release',opened)
  move('clear',b,h,p,.06)
  move('observe',tx['park'],tx['park_z'],p)
 n=len(pts)
 while len(pts)%16: add(q,width)
 print('ticks',n,'rate',np.abs(np.diff(np.array(pts)[:,:6],axis=0)).max()*20)
 dest.mkdir(exist_ok=True)
 (dest/'planned.json').write_text(json.dumps(dict(initial=g.origin.tolist(),time=ref['time'],config=config,sections=sections,points=pts),allow_nan=False))
if __name__=='__main__':
 dest=j/sys.argv[1]
 gen(json.loads((dest/'config.json').read_text()),dest)
