"""Two rigid objects and a paper-free table in the project dual camera renderer."""
import os
import subprocess
from functools import lru_cache

import numpy as np
from scipy.spatial.transform import Rotation
from rua_harness.vision.cameras import Camera
from rua_harness.vision.rgbd import DepthView

from harness_vision import WORK, NAMES, compile_renderer
import views
from block_tasks import stripes

ASSETS = WORK/"block_assets"
COLORS = ((1.,.68,.005),(.015,.175,.92))


def cube_mesh(group,color):
    # Duplicate vertices across faces so lighting preserves the rigid edges.
    vertices = []
    for axis in np.eye(3):
        for sign in (-1,1):
            n = sign*axis
            a,b = np.roll(n,1),np.roll(n,2)
            for u,v in ((-1,-1),(1,-1),(1,1),(-1,-1),(1,1),(-1,1)):
                vertices.append([*((n+u*a+v*b)*.04),*n,*color,group,0.,0.])
    return np.asarray(vertices,dtype="f")


@lru_cache(maxsize=1)
def build():
    ASSETS.mkdir(exist_ok=True)
    with (views.ASSETS/"up.bin").open("rb") as f:
        n,k = np.fromfile(f,"i",2)
        src = np.fromfile(f,"f",12*n).reshape(-1,12)
        faces = np.fromfile(f,"i",k).reshape(-1,3)
    paper = (src[:,9]==13)&((src[:,6:9]==np.float32([.92,.91,.87])).all(1)|
                            (src[:,6:9]==np.float32([.96,.47,.002])).all(1))
    if paper.sum()!=40:
        raise ValueError("Check the workcell mesh version")
    keep = (src[:,9]!=12)&~paper
    ids = keep.cumsum()-1
    triangles = ids[faces[keep[faces].all(1)]].ravel()
    fixed = src[keep]
    vertices = np.vstack([fixed,cube_mesh(12,COLORS[0]),cube_mesh(14,COLORS[1])])
    indices = np.r_[triangles,np.arange(len(fixed),len(vertices))].astype("i")
    with (ASSETS/"blocks.bin").open("wb") as f:
        np.array([len(vertices),len(indices)],"i").tofile(f)
        vertices.tofile(f)
        indices.tofile(f)
    markers = []
    for _,x,y,w,h,color in stripes():
        rect = cube_mesh(13,color)
        rect[:,:3] = rect[:,:3]*[w/.08,h/.08,.00012/.08]+[x,y,.80012]
        markers.append(rect)
    marked = np.vstack([vertices,*markers])
    triangles = np.r_[indices,np.arange(len(vertices),len(marked))].astype("i")
    with (ASSETS/"marked.bin").open("wb") as f:
        np.array([len(marked),len(triangles)],"i").tofile(f)
        marked.tofile(f)
        triangles.tofile(f)
    # Matrices 0..11 arm, 12 yellow, 13 blue, 14..15 cameras. Group 13 stays fixed.
    src = (views.ASSETS/"draw.cpp").read_text()
    src = src[:src.index(" if(k==12){")]+"""
 mat4 xf=(k==13)?mat4(1.):frames[k==14?13:k];
 vec4 w=xf*vec4(pt,1.);
 albedo=col; normal=mat3(xf)*n; world=w.xyz; localP=p; id=k;
 """+src[src.index("vec3 c=(frames[14+cam]"):]
    src = src[:src.index(" if(id==12){")]+"""
 if(id==12 || id==14){
   lit=.55+.34*max(0.,dot(n,key))+.16*max(0.,dot(n,fill))+.12*n.z;
   spec*=.35;
   occ*=.78+.22*smoothstep(.8,.815,world.z);
 }else if(id==13 && abs(world.z-.8)<.035){
   for(int j=12;j<=13;j++){
     vec3 a=frames[j][3].xyz;
     float h=max(0.,a.z-.84);
     vec2 d=abs(world.xy-a.xy+vec2(-.22,.16)*(h+.04));
     vec2 uv=max(d-.035,vec2(0.))/(.016+h*.35);
     occ*=1.-.65*exp(-dot(uv,uv)-h*6.);
   }
 """+src[src.index("   for(int j=5;j<9;j++)"):]
    src = src.replace("if(id==12) {lit*=.88;spec*=.3;}else if(id!=13 || color.r<.8)",
                      "if(id!=12 && id!=14 && (id!=13 || color.r<.8))")
    compile_renderer(src,ASSETS/"rgbd")
    review = src.replace("float z=-c.z;", "if(cam==0)c.xy*=2.18; float z=-c.z;")
    compile_renderer(review,ASSETS/"draw",depth=False)


def camera_pair(arms):
    return np.stack([np.broadcast_to(views.cache["up"]["beam"],arms[:,6].shape),
                     arms[:,6]@views.cache["up"]["wrist"]],axis=1)


def packets(arms,cubes,review=False,marked=False):
    state = np.concatenate([arms,cubes],axis=1)
    frames = np.tile(np.eye(4),(len(arms),14,1,1))
    frames[:,:,:3,3] = state[:,:,:3]
    frames[:,:,:3,:3] = Rotation.from_quat(state[:,:,3:].reshape(-1,4)).as_matrix().reshape(-1,14,3,3)
    pair = camera_pair(frames)
    if review:
        # A closer oblique review camera. Model observations always use the calibrated pair.
        eye = np.array([-.28,.16,1.20])
        if marked:
            eye = np.array([-.19,.32,1.53])
        z = eye-([-.03,-.305,.89] if marked else [-.03,-.36,.91])
        z /= np.linalg.norm(z)
        x = np.cross([0,0,1],z)
        x /= np.linalg.norm(x)
        pair[:,0,:3,:3] = np.stack([x,np.cross(z,x),z],axis=1)
        pair[:,0,:3,3] = eye
    pack = np.c_[frames.reshape(-1,224),np.linalg.inv(pair).reshape(-1,32),
                 np.zeros((len(arms),5)),pair[:,:,:3,3].reshape(-1,6)].astype("f")
    return pack,pair


def draw(rgbd=False,marked=False):
    return subprocess.Popen(["stdbuf","-o0",str(ASSETS/("rgbd" if rgbd else "draw")),str(ASSETS/("marked.bin" if marked else "blocks.bin"))],
        cwd=views.ASSETS,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
        env=dict(os.environ,__GL_SHADER_DISK_CACHE="0",
                 __EGL_VENDOR_LIBRARY_FILENAMES="/usr/share/glvnd/egl_vendor.d/10_nvidia.json"))


def render(obs,step,marked=False):
    assert np.array_equal(obs["links"],views.cache["up"]["links"][:-1])
    pack,poses = packets(obs["arms"],obs["cubes"])
    with draw(True,marked) as proc:
        raw = proc.communicate(pack.tobytes())[0]
    count = 2*528*896
    rgb = np.frombuffer(raw,"u1",count=count*4).reshape(2,528,896,4)[:,:,:,:3]
    d = np.frombuffer(raw,"f",offset=4*count).reshape(2,528,896)
    z = .0080032/(1.00040016-d)
    z[d>=1] = 0.
    return {c:DepthView(c,rgb[i].copy(),z[i],Camera(c,426.,poses[0,i],896,528),
                        np.zeros_like(z[i],bool),step=step) for i,c in enumerate(NAMES)}


def fit_cubes(view):
    """Fit the two horizontal axes of upright 80 mm cubes in the fixed RGB-D image."""
    r,g,b = view.image.transpose(2,0,1).astype(float)
    masks = {"黄":(r>150)&(g>120)&(b<85), "蓝":(b>145)&(b>1.7*g)&(r<80)}
    result = {}
    for label,mask in masks.items():
        y,x = np.nonzero(mask & view.valid())
        pts = view.back_project(x,y,view.depth[y,x])
        if len(pts)<50:
            continue
        z = np.percentile(pts[:,2],98)
        top = pts[abs(pts[:,2]-z)<.001]
        side = pts[(pts[:,2]<z-.004)&(pts[:,2]>z-.076)]
        if len(top)<20 or len(side)<30 or min(np.ptp(top[:,:2],axis=0))<.065:
            continue
        # The fixed camera looks toward -Y. Reject rotated/occluded faces and retain
        # the regular SAM 3 measurement in that case.
        front = np.median(side[:,1])
        if np.mean(abs(side[:,1]-front)<.001)<.65:
            continue
        if not .075<np.ptp(top[:,0])<.082 or abs(front-top[:,1].max())>.005:
            continue
        x = (top[:,0].max()+top[:,0].min())/2
        result[label] = np.round([x,front-.04,z-.04],4).tolist()
    return result


def centers(view):
    cubes = fit_cubes(view)
    if len(cubes)!=2 or any(abs(p[2]-.84)>.002 for p in cubes.values()):
        raise ValueError("Expected two upright tabletop cubes in the initial view")
    return {name:p[:2] for name,p in cubes.items()}
