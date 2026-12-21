"""Read-only scoring from recorded physical states. No access by the model or IK worker."""
import json
from pathlib import Path
import sys
import numpy as np
from scipy.spatial.transform import Rotation

from motion_sim import read_tcp
from simulator import longest


def deviation(path):
    return np.linalg.norm(path,axis=-1)


def assess(name,pos,width,rot,log,start,goal):
    """TCP in mm, width in mm, actual sampled tool rotation matrices."""
    delta=pos-pos[0]
    yaw=np.degrees(np.unwrap(np.arctan2(rot[:,1,0],rot[:,0,0])))
    yaw-=yaw[0]
    angle=np.degrees(Rotation.from_matrix(rot@rot[0].T).magnitude())
    free=width.min()>140
    if name=="rectangle":
        corners=np.array([[0,0,0],[80,0,0],[80,50,0],[0,50,0],[0,0,0]])
        errors=[]
        k=0
        for a,b in zip(corners,corners[1:]):
            d=deviation(delta[k:]-b)
            end=k+d.argmin()
            errors.append(max(d.min(),deviation(delta[k:end+1]-np.clip(
                delta[k:end+1],np.minimum(a,b),np.maximum(a,b))).max()))
            k=end
        err=max(*errors,deviation(delta[-1]))
        ok=err<3 and free and angle.max()<1
        return bool(ok),f"沿四条边最大偏差 {err:.2f} mm，回到起点误差 {deviation(delta[-1]):.2f} mm"
    if name=="arc":
        pivot=pos[:,:2]-[70.,-338.]
        sweep=np.degrees(np.unwrap(np.arctan2(pivot[:,1],pivot[:,0])))
        sweep-=sweep[0]
        stop=sweep.argmax()
        radius_err=abs(deviation(pivot[:stop+1])-100).max()
        ok=(abs(sweep.max()-25)<1 and radius_err<2 and abs(yaw[stop]-25)<1
            and deviation(delta[-1])<3 and angle[-1]<1 and abs(delta[:,2]).max()<3)
        return bool(ok),f"实际转过 {sweep.max():.2f}°，圆弧半径最大误差 {radius_err:.2f} mm，回位误差 {deviation(delta[-1]):.2f} mm"
    if name=="grip":
        close=(width<3)
        ok=(np.any(close & (abs(delta[:,2])<2)) and np.any(close & (abs(delta[:,2]-60)<2))
            and width[-1]>140 and abs(delta[-1,2]-60)<2 and deviation(delta[:,:2]).max()<2)
        return bool(ok),f"最低开度 {width.min():.1f} mm，上移 {delta[-1,2]:.1f} mm，最终开度 {width[-1]:.1f} mm"
    if name=="hover":
        err=deviation(pos[-1,:2]-goal)
        ok=(err<10 and abs(pos[-1,2]-1020)<3 and free and not log[:,6].any())
        return bool(ok),f"水平距纸心 {err:.1f} mm，最终高度 {pos[-1,2]:.1f} mm"
    if name=="transfer":
        held=longest((log[:,2]>=15)&(log[:,5]>0)&(log[:,4]==0))
        distance=start+log[-1,:2]-goal
        ok=held>=5 and (abs(distance)<[77.5,95]).all() and log[-1,4] and not log[-1,6]
        return bool(ok),f"玩偶最高抬升 {log[:,2].max():.1f} mm，双指持物离桌 {held/20:.2f} s，最终距纸心 {deviation(distance):.1f} mm"
    x,y,z=delta[-1]
    return None,(f"净位移 X {x:+.2f}、Y {y:+.2f}、Z {z:+.2f} mm，"
                 f"开度范围 {width.min():.2f}–{width.max():.2f} mm")


def score(base):
    def load(name):
        return json.loads((base/name).read_text())
    layout=load("scenes/layout.json")
    events=load("episode.json")
    contacts=load("contacts.json")
    lanes=events["lanes"]
    with np.load(base/"results.npz") as data:
        actual=data["points"][:,1:events["limit"]+1].copy()
        actual[:,:,6]*=1000
        submitted=data["pred"].transpose(1,0,2,3).reshape(len(lanes),-1,7)
        np.testing.assert_allclose(actual,submitted,atol=1e-7,rtol=0)
        log=data["log"]
        arms=data["arm"]
        samples=arms[::3]
        assert len(log)==len(samples) and np.isfinite(arms).all() and np.isfinite(log).all()
        position=read_tcp(samples,events["calibration"]["tips"])*1000
        width=(deviation(samples[:,:,10,:3]-samples[:,:,11,:3])-.015)*1000
        states=data["state"]
        np.testing.assert_allclose(width,states[:,:,6],atol=.001)
    verdicts=[]
    for i,(lane,case) in enumerate(zip(lanes,layout["cases"],strict=True)):
        pos=position[:,i]
        rot=Rotation.from_quat(samples[:,i,7,3:]).as_matrix()
        result,note=assess(lane["name"],pos,width[:,i],rot,log[:,i],
                           np.array([case["x_mm"],case["y_mm"]]),np.array(layout["goal_mm"]))
        active=[m for m in lane["motions"] if "actual" in m]
        error=[]
        for m in active:
            end=m["end"]
            np.testing.assert_allclose(pos[end],np.asarray(m["actual"]["xyz"])*1000,atol=.001)
            error.append(deviation(pos[end]-np.asarray(m["at"])*1000))
        row=dict(name=lane["name"],ok=result,note=note,status=lane["status"],
                 model_queries=len(lane["turns"]),executed=len(active),
                 rejected=sum("error" in m for m in lane["motions"]),
                 max_endpoint_error_mm=round(float(max(error)),3) if error else None,
                 unexpected=contacts[i],final_mm=pos[-1].round(3).tolist())
        print(row,flush=True)
        verdicts.append(row)
    (base/"scores.json").write_text(json.dumps(verdicts,indent=2,ensure_ascii=False,allow_nan=False))
    return verdicts,position,width


if __name__=="__main__":
    score(Path(sys.argv[1]))
