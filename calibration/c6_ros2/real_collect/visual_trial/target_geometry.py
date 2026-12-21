"""Camera ray and grasp geometry shared by a trial and its read-only preview."""
import numpy as np
from scipy.spatial.transform import Rotation
from sim_ros2.table_layout import GOAL


def geometry(site, lens, cam, ref, park):
    x,y=(np.array(site['uv'])-[lens['cx'],lens['cy']])/[lens['fx'],lens['fy']]
    k1,k2,p1,p2,k3=lens['coefficients']
    rr=x*x+y*y
    a=1+rr*(k1+rr*(k2+rr*k3))
    ray=cam[:3,:3]@np.array([x*a+2*p1*x*y+p2*(rr+2*x*x),-(y*a+p1*(rr+2*y*y)+2*p2*x*y),-1])
    origin=cam[:3,3]
    surface=origin+ray*site['depth_mm']*.001
    # Project the silhouette centre to the head midplane rather than the top fur.
    head=origin+ray*((.847-origin[2])/ray[2])
    yaw=Rotation.from_euler('z',site['edge_deg'],degrees=True)
    axis=yaw.apply([1.,0.,0.])
    toward_head=axis if site['head']=='right' else -axis
    body=head-.046*toward_head
    pick=body+site['offset_mm']*.001*toward_head+np.array([0,0,site['height_mm']*.001])
    drop=pick+np.r_[np.subtract(GOAL,body[:2]),0.]
    r=yaw*Rotation.from_euler('y',-site['pitch'],degrees=True)*Rotation.from_matrix(np.diag([1.,-1.,-1.]))
    print('head, surface, body, pick, drop mm',*[np.round(pt*1000,2) for pt in (head,surface,body,pick,drop)])
    d=dict(source='direct_wrist_rgbd',snapshot=ref['time'],initial_q_deg=park.tolist(),control_hz=20,
           goal_mm=(1000*np.array(GOAL)).tolist(),pick_mm=(pick*1000).tolist(),drop_mm=(drop*1000).tolist(),
           site=site)
    return d,pick,drop,r
