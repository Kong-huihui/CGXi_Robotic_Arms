"""Closed-loop C6 motion tools in Isaac Sim. No real controller, target list or grasp script."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation
from rua_harness.benches.pose import angles_of, nearest

import geometry
import infer
import motion_api
import simulator
import views
from closed import render_observation

PACKET=16
HOME=[*simulator.LAYOUT["initial_q_deg"],simulator.LAYOUT["initial_gap_mm"]]


def landmarks(rgb,arms):
    """Locate initial landmarks only via fixed camera components and dual RGB registration."""
    beam=geometry.Camera("beam",geometry.wrist_rgb.SOURCE_F,views.cache["up"]["beam"],
                         *geometry.wrist_rgb.SOURCE)
    r,g,b=rgb[:240].astype(float).transpose(2,0,1)
    orange=(r>130)&(g>75)&(b<115)&(r>1.65*b)
    _,_,stats,centers=cv2.connectedComponentsWithStats(orange.astype("u1"))
    tabs=centers[(stats[:,4]>10)&(stats[:,4]<200)]
    toy=centers[(stats[:,4]>=200)&(stats[:,4]<2000)]
    if len(tabs)!=4 or len(toy)!=1:
        return "No reliable initial landmarks; use images.",{}
    goal=geometry.tape_center(rgb[:240],beam,tabs.mean(axis=0)*2+.5)
    xy=geometry.project(beam,toy*2+.5,geometry.ROOT_MM)[0]
    options=[]
    for face in ("up","down"):
        for end in ("top","bottom"):
            pose,mse=geometry.refine(arms,face,end,rgb,np.r_[xy,0.])
            options.append((mse,face,end,pose))
    _,face,end,(x,y,yaw)=min(options,key=lambda v:v[0])
    head=np.array([x,y])+np.array([np.cos(np.radians(yaw)),np.sin(np.radians(yaw))])*(
        -geometry.HEAD_OFFSET_MM if end=="top" else geometry.HEAD_OFFSET_MM)
    def point(x,y,z):
        return f"({x/1000:.3f},{y/1000:.3f},{z/1000:.3f})"
    text=(f"plush centre {point(x,y,geometry.ROOT_MM)}, head {point(*head,geometry.ROOT_MM)}, "
          f"long axis yaw {yaw:g}. Paper centre {point(*goal,geometry.TABLE_MM)}.")
    return text,dict(head=(np.r_[head,geometry.ROOT_MM]/1000).round(3).tolist(),
                     paper=(np.r_[goal,geometry.TABLE_MM]/1000).round(3).tolist())


def read_tcp(arms,tips):
    """Actual tip midpoint from the two measured pad transforms, in metres."""
    pads=arms[...,10:12,:]
    rot=Rotation.from_quat(pads[...,3:].reshape(-1,4)).as_matrix().reshape(*pads.shape[:-1],3,3)
    return (pads[...,:3]+np.einsum("...nij,nj->...ni",rot,np.asarray(tips)[:,:3])).mean(axis=-2)


def measured(obs,i,calib,asked):
    arms=obs["arms"][i]
    tcp=read_tcp(arms,calib["tips"])
    tool=Rotation.from_quat(arms[7,3:]).as_matrix() @ np.asarray(calib["mount"]).T
    angles=nearest(angles_of(tool),asked)
    return dict(xyz=tcp.tolist(),angles=list(angles),gap_mm=float(obs["state"][i,-1]))


def describe(state):
    x,y,z=state["xyz"]
    p,yaw,r=state["angles"]
    return (f"TCP=({x:.3f},{y:.3f},{z:.3f}), pitch {p:g}, yaw {yaw:g}, roll {r:g}, "
            f"gap {state['gap_mm']/1000:.3f} m")


def receive(worker):
    for line in worker.stdout:
        if line.startswith("C6_TCP "):
            return json.loads(line[7:])
    raise RuntimeError("Isaac IK process exited without a result")


def compile_one(worker,cmd,initial,actual,angles,remaining):
    payload=dict(action=cmd,last=initial,actual=actual,angles=angles,remaining=remaining)
    worker.stdin.write(json.dumps(payload,allow_nan=False)+"\n")
    worker.stdin.flush()
    return receive(worker)


class Lane:
    def __init__(self,task):
        self.log=dict(**task,turns=[],motions=[],status="running")
        self.todo=[]
        self.history=[]
        self.feedback=""
        self.angles=[90.,0.,0.]
        self.last=HOME.copy()
        self.next_step=0
        self.pending=None
        self.points=np.empty((0,7))


class Driver:
    def __init__(self,folder,tasks,case,worker,agent,limit,max_turns):
        self.folder=folder
        self.worker=worker
        self.case=case
        self.limit=limit
        self.max_turns=max_turns
        self.lanes=[Lane(t) for t in tasks]
        self.calib=receive(worker)
        info,self.query=agent
        self.report=dict(simulation_only=True,control_hz=20,physics_hz=240,render_hz=60,
                         model=info,calibration=self.calib,limit=limit,max_turns=max_turns,
                         lanes=[l.log for l in self.lanes])

    def save(self):
        (self.folder/"episode.json").write_text(json.dumps(self.report,ensure_ascii=False,indent=2,
                                                          allow_nan=False))

    def ask(self,i,step,obs,state):
        lane=self.lanes[i]
        records=lane.log["turns"]
        if len(records)>=self.max_turns:
            lane.log.update(status="turn_limit",end_step=step)
            return
        rgb=render_observation(obs,i,self.case["face"])
        name=f"lane_{i+1}_turn_{len(records)+1}.png"
        Image.fromarray(rgb).save(self.folder/name)
        if "landmarks" not in self.report:
            self.report["landmarks"],self.report["refs"]=landmarks(rgb,obs["arms"][i])
        if lane.log["motions"] and not lane.feedback and self.report["refs"]:
            distances=[(np.linalg.norm(np.subtract(state["xyz"],v)),k) for k,v in self.report["refs"].items()]
            distance,key=min(distances)
            opening="OPEN" if round(state["gap_mm"])==145 else f"{state['gap_mm']:.1f} mm apart"
            lane.feedback=(f"Previous move completed. The current TCP is {distance*1000:.0f} mm from the "
                           f"measured {key}. The jaws are {opening}. If you already reached an object, "
                           "do not try to approach it again. Advance the task using the other tools.")
            # Report motor command vs measured travel. No contact oracle,
            # automatic regrasp, or branch on whether a toy is held.
            if lane.log["motions"][-1]["name"]=="gripper":
                lane.feedback=(f"Gripper target width {lane.last[6]:.2f} mm, measured width "
                               f"{state['gap_mm']:.1f} mm. A substantially wider measured gap after "
                               "closing suggests an object between the fingers. Use current images "
                               "to decide. Initial object positions can be stale.")
        instruction=motion_api.prompt(lane.log["task"],self.report["landmarks"],describe(state),
                                      lane.history,lane.feedback)
        lane.feedback=""
        answer=self.query(rgb,instruction,max_new_tokens=384)
        item=dict(step=step,image=name,state=state,prompt=instruction,**answer)
        records.append(item)
        try:
            decoded=motion_api.decode(answer["raw"],self.report["refs"])
            item["calls"]=decoded
            lane.todo=decoded.copy()
            print("MODEL",i+1,step,[a["code"] for a in decoded],flush=True)
        except (TypeError,ValueError,OverflowError,SyntaxError) as exc:
            item["parse_error"]=str(exc)
            lane.history.append(f"Cell rejected without motion: {exc}")
            print("PARSE",i+1,step,answer["raw"],str(exc),flush=True)
        self.save()

    def advance(self,i,step,obs):
        lane=self.lanes[i]
        if step<lane.next_step or lane.log["status"]!="running":
            return
        state=measured(obs,i,self.calib,lane.angles)
        if lane.pending is not None:
            lane.pending["actual"]=state
            lane.history.append(lane.pending["code"]+" measured "+describe(state))
            lane.pending=None
            if not lane.todo:
                lane.log.update(status="cell_complete",end_step=step)
                self.save()
                return
        if not lane.todo:
            self.ask(i,step,obs,state)
            if not lane.todo:
                return
        cmd=lane.todo.pop(0)
        op=cmd["name"]
        if op in motion_api.OBSERVE:
            # The next turn carries measured state and images already.
            if lane.todo:
                return self.advance(i,step,obs)
            return
        if op=="finish":
            lane.log.update(status="model_finished",end_step=step)
            self.save()
            return
        result=compile_one(self.worker,cmd,lane.last,state["xyz"],lane.angles,self.limit-step)
        rec=dict(turn=len(lane.log["turns"]),step=step,before=state,**cmd)
        lane.log["motions"].append(rec)
        if "error" in result:
            rec.update(error=result["error"])
            lane.history.append(cmd["code"]+" NOT EXECUTED: "+result["error"]+". Revise the pose.")
            if result.get("feasible_pitch"):
                rec["feasible_pitch"]=result["feasible_pitch"]
                choices=" and ".join(map(str,rec["feasible_pitch"]))
                pitch=cmd.get("pitch") if cmd.get("pitch") is not None else lane.angles[0]
                lane.feedback=(f"Preflight result for that exact destination: feasible pitch choices are "
                               f"{choices} degrees. Pitch {pitch:g} fails. Keep xyz and choose a feasible "
                               "pitch if the instruction permits. Retry now.")
            else:
                lane.feedback="The last move did not execute. Revise your request or finish. Do not repeat it."
            lane.todo=[]
            print("NOT EXECUTED",i+1,step,result["error"],flush=True)
        elif cmd.get("dry_run"):
            rec.update(preflight=True)
            lane.history.append(cmd["code"]+" reachable, dry run only")
        else:
            path=np.asarray(result["points"])
            # Include settling and packet alignment, never synthesize another motion.
            span=((len(path)+4+PACKET-1)//PACKET)*PACKET
            if step+span>=self.limit:
                rec["error"]="time_limit"
                lane.log.update(status="time_limit",end_step=step)
                return
            lane.points=np.pad(path,((0,span-len(path)),(0,0)),mode="edge")
            lane.next_step=step+span
            lane.last=path[-1].tolist()
            lane.angles=result["angles"]
            rec.update(at=result["at"],angles=lane.angles,samples=len(path),end=lane.next_step,
                       requested_gap_mm=lane.last[6],ik_error_mm=result.get("ik_error_mm",0.))
            lane.pending=rec
        self.save()

    def __call__(self,step,obs):
        if step==0:
            for key in ("arms","plush","comp"):
                np.testing.assert_allclose(obs[key],np.repeat(obs[key][:1],len(self.lanes),axis=0),
                                           atol=5e-5,rtol=0)
        packets=[]
        for i,lane in enumerate(self.lanes):
            self.advance(i,step,obs)
            if step<lane.next_step:
                offset=len(lane.points)+step-lane.next_step
                packets.append(lane.points[offset:offset+PACKET])
            else:
                packets.append(np.tile(lane.last,(PACKET,1)))
        return np.stack(packets)


def run(base,tasks,scene,limit,max_turns):
    base.mkdir(parents=True,exist_ok=True)
    scenes=base/"scenes"
    scenes.mkdir()
    case=simulator.CASES[scene-1]
    for name in ("closed_loop.py",case["scene"]):
        shutil.copyfile(simulator.SCENES/name,scenes/name)
    layout=dict(simulator.LAYOUT,cases=[case]*len(tasks))
    (scenes/"layout.json").write_text(json.dumps(layout,indent=2))
    agent=infer.load_agent()
    cmd=["bash","fast_rua_c6/plan.sh","--tcp"]
    with subprocess.Popen(cmd,cwd=simulator.ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          text=True) as worker:
        policy=Driver(base,tasks,case,worker,agent,limit,max_turns)
        folder=simulator.stream(base,scenes/"closed_loop.py",limit,len(tasks),policy)
    for lane in policy.lanes:
        if lane.log["status"]=="running":
            lane.log.update(status="time_limit",end_step=limit)
    policy.save()
    for name in ("contacts.json","results.npz"):
        shutil.copyfile(folder/name,base/name)
    print("Saved",base,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out",type=Path)
    parser.add_argument("--task",action="append",help="One free-form request per simulation lane")
    parser.add_argument("--scene",type=int,choices=range(1,5),default=1)
    parser.add_argument("--steps",type=int,default=1600)
    parser.add_argument("--turns",type=int,default=8)
    args=parser.parse_args()
    if args.steps<16 or args.steps%PACKET or args.turns<1:
        parser.error("Use a positive multiple of 16 steps and at least one turn")
    tasks=(json.loads(Path(__file__).with_name("motion_tasks.json").read_text()) if not args.task
           else [dict(name=f"custom{i}",title=f"指令 {i}",task=t) for i,t in enumerate(args.task,1)])
    if not 1<=len(tasks)<=5:
        parser.error("Run between one and five instructions in the same batch")
    run(args.out.resolve(),tasks,args.scene,args.steps,args.turns)
