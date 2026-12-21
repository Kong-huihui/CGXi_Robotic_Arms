"""Stack or separate two rigid cubes by language in Isaac Sim. No hardware interface."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from unittest.mock import patch

import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation
from rua_harness.kernel.host import Stop
from rua_harness.real.franka.robolab_proxy import Robot
from rua_harness.runtime import episode

import blocks_vision as vision
import harness_sim as hs
import simulator
from block_tasks import COLORS as NAMES, ZONES, PROMPTS, goal_of, starts, write_stage


HERE = Path(__file__).resolve().parent
DEFAULTS = ("把黄色方块叠在蓝色方块上。","把蓝色方块叠在黄色方块上。")



def order(text):
    """Only the reference policy and the independent judge use this parser."""
    t = re.sub(r"[\s，,。.!！、：:]","",text.lower()).replace("yellow","黄").replace("blue","蓝")
    t = re.sub("颜色|色|方块|积木|立方体|cube|block|the","",t)
    t = re.sub(r"^(请)?(把|将)?(两个)?(按顺序)?(叠在一起|叠放|堆叠)?(?=[黄蓝从])","",t)
    for a,b in (NAMES,NAMES[::-1]):
        if re.fullmatch(fr"(?:请)?(?:把|将|放|stack|put|place)?{a}(?:叠放|堆叠|放置|放|叠|堆|摞)?(?:到|在){b}(?:的)?(?:上方|上面|上边|上层|上)",t):
            return a,b
        if re.fullmatch(fr"(?:stack|put|place)?{a}(?:ontopof|on|above|onto){b}",t):
            return a,b
        if re.fullmatch(fr"{a}在?上[面层]?{b}在?下[面层]?|{b}在?下[面层]?{a}在?上[面层]?|从下到上{b}{a}|从上到下{a}{b}",t):
            return a,b
    raise ValueError("请明确上下顺序，例如「黄在上，蓝在下」或「把蓝色方块叠在黄色方块上」")


def assess(cubes,contacts,top,goal=None):
    """Evaluate actual dynamic bodies and their contact pairs after release."""
    assert cubes.shape[1:]==(2,7) and contacts.shape==(len(cubes)*4,2,5)
    assert len(cubes)>=120
    i = NAMES.index(top) if top else 0
    j = 1-i
    positions = cubes[:,:,:3]*1000.
    recent = positions[-120:]
    gap = recent[:,i]-recent[:,j]
    xy = np.linalg.norm(gap[:,:2],axis=1)
    drift = np.linalg.norm(recent-recent[-1],axis=-1)
    rot = Rotation.from_quat(cubes[-120:,:,3:].reshape(-1,4)).as_matrix()
    tilt = np.degrees(np.arccos(np.clip(rot[:,2,2],-1,1)))
    end = contacts[-480:]
    pickups = []
    for k in range(2):
        both = contacts[:,k,0]&contacts[:,k,1]&~contacts[:,k,2]
        high = np.repeat(positions[:,k,2]>860,4)
        pickups.append(float(simulator.longest(both&high)/240))
    pickup = min(pickups) if goal else pickups[i]
    tests = dict(grasp=pickup>=.25,released=not end[:,:,[0,1,4]].any(),
                 stable=drift.max()<1. and tilt.max()<4)
    if top:
        tests.update(aligned=xy.max()<=8,
                     height=np.max(abs(gap[:,2]-80))<2 and np.max(abs(recent[:,j,2]-840))<2,
                     supported=end[:,i,3].mean()>.95 and end[:,j,2].mean()>.95)
    else:
        tests.update(height=np.max(abs(recent[:,:,2]-840))<2,
                     supported=(end[:,:,2].mean(axis=0)>.95).all() and not end[:,:,3].any())
    if goal:
        errors = np.linalg.norm(recent[:,:,:2]-goal.centers*1000,axis=-1)
        tests["target"] = errors.max()<=8
    tests = {k:bool(v) for k,v in tests.items()}
    note = f"中心水平偏差 {xy[-1]:.2f} mm，中心高差 {gap[-1,2]:.2f} mm，末两秒最大漂移 {drift.max():.3f} mm"
    details = dict()
    if goal:
        details.update(zones=goal.zones,errors_mm=errors[-1].round(3).tolist(),
                       held_s=np.round(pickups,3).tolist())
        note = "，".join(f"{c}块距{z}中心 {d:.2f} mm" for c,z,d in zip(NAMES,goal.zones,errors[-1]))
        if top:
            note += f"，两块水平偏差 {xy[-1]:.2f} mm"
        note += f"，末两秒最大漂移 {drift.max():.3f} mm"
    return dict(**details,ok=all(tests.values()),checks=tests,note=note,top=top,bottom=NAMES[j] if top else "",
                pickup_s=round(pickup,3),peak_lift_mm=round(float(positions[:,i,2].max()-840),2),
                offset_mm=round(float(xy[-1]),3),dz_mm=round(float(gap[-1,2]),3),
                drift_mm=round(float(drift.max()),4),tilt_deg=round(float(tilt.max()),3),
                final_mm=positions[-1].astype(float).round(3).tolist())


class BlockHost(hs.Host):
    def _measure(self,target,*,cams="auto"):
        obj = super()._measure(target,cams=cams)
        if not obj.found or "over_shoulder" not in obj.views:
            return obj
        label = obj.label.lower()
        color = "黄" if "yellow" in label or "黄" in label else "蓝" if "blue" in label or "蓝" in label else None
        center = vision.fit_cubes(self.views()["over_shoulder"]).get(color)
        if center is not None and np.linalg.norm(np.subtract(center,obj.center))<.05:
            self.log(dict(kind="rigid_fit",label=label,raw=obj.center,center=center))
            obj.center_xyz = tuple(center)
            obj.size = (.08,.08,.08)
            obj.top = center[2]+.04
            obj.grip_yaw = 0.
            obj.round = False
            if abs(center[2]-.84)<.002:
                obj.on, obj.on_z = "table", .8
            obj.notes.append("Center fitted to the top and front faces of the rigid 80 mm cube.")
        return obj

    def views(self,cams=None):
        s = self.session
        if self._views is None or self._views[0]!=s.step:
            self._views = s.step,vision.render(s.obs,s.step,s.goal is not None)
        return self._views[1]


class BlockSession(hs.C6):
    host_type = BlockHost
    bench = "c6_blocks"
    completed = False
    goal = None

    @property
    def over(self):
        return self.completed or super().over

    def over_text(self):
        return "Both blocks are stable at the requested positions and the hand is clear." if self.completed else super().over_text()

    def dispatch(self,name,args,kwargs):
        if self.over:
            raise Stop(self.over_text())
        result = super().dispatch(name,args,kwargs)
        if (self.obs is not None and "recent" in self.obs and name in hs.motion_api.MOTION
                and self.state["xyz"][2]>.99 and self.state["gap_mm"]>100):
            checks = assess(self.obs["recent"],self.obs["contacts"],self.top,self.goal)["checks"]
            # The full pickup history is verified separately at scoring time.
            self.completed = all(v for k,v in checks.items() if k!="grasp")
        return result

    def prepare_scene(self):
        scenes = self.base/"scenes"
        scenes.mkdir()
        shutil.copyfile(HERE/"blocks_physics.py",scenes/"closed_loop.py")
        layout = dict(stage=str(HERE/"blocks.usda"),initial_q_deg=hs.motion_sim.HOME[:6],
                      initial_gap_mm=hs.motion_sim.HOME[6])
        if self.goal:
            stage = scenes/"table.usda"
            write_stage(stage,self.data["starts"])
            layout["stage"] = str(stage)
        (scenes/"layout.json").write_text(json.dumps(layout,indent=2))

    def open(self,settings,rec,attach):
        super().open(settings,rec,attach)
        self.xy = vision.centers(self.host.views()[vision.NAMES[0]])
        self.data.update(centers_rgbd=self.xy,side_m=.08,task_type="stack" if self.top else "split")
        Image.fromarray(np.vstack(list(self.frames().values()))).save(self.base/"initial.png")

    def card(self,settings):
        text,info = super().card(settings)
        yellow,blue = (self.xy[n] for n in NAMES)
        text += f"""
The instruction is given in Chinese or English. Follow its color order. Yellow = 黄色, blue = 蓝色.
Initial RGB-D measurements are complete. The calibrated top and front faces give these
centre coordinates in metres:
yellow_x = {yellow[0]:.4f}
yellow_y = {yellow[1]:.4f}
blue_x = {blue[0]:.4f}
blue_y = {blue[1]:.4f}
Use the numbers directly in robot.goto((x, y, z), pitch=90, yaw=0) for each stationary
object. Each coordinate is a single number. No further measurement is needed before contact.
Both objects are rigid 80 mm cubes on the table. The lower cube stays where it is.
The right arm starts fully open. A closed hand cannot slide over a rigid block. Use
grip='open' on approach AND descent. A goto grip argument acts immediately, not on arrival.
Calibration at pitch 90, yaw 0: at fingertip Z=0.852 m on the table the pads straddle
the sides. Only there, robot.gripper(0.53) gives a 77 mm target for grasping an 80 mm cube.
Omitting grip during transfer retains this target. The corresponding release height on
one cube is Z=0.935 m. Clearance Z >= 1.010 for carrying.
Group related motions in a Python cell. The episode ends once the stack is stable and the
open hand is clear above Z=0.99. Otherwise verify visually and call finish when done."""
        if self.goal:
            text = text.replace("The lower cube stays where it is.",f"""
Both cubes must move. Fixed marked destinations, in metres:
A_x = {ZONES['A'][0]}
A_y = {ZONES['A'][1]}
B_x = {ZONES['B'][0]}
B_y = {ZONES['B'][1]}
For 叠放, move the bottom color (在下) to the named zone first, then the top color
(在上) onto it. For separate destinations, place each color on the table at its own zone.
Each transfer starts with an open approach. Copy numeric assignments into Python before use.
The release height for a table placement is Z=0.855 m. Open fully before withdrawing.""")
            text = text.replace("the stack is stable","both cubes are stable at the requested destinations")
        return text,dict(info,centers_rgbd=self.xy)

    def score(self):
        with np.load(self.base/"results.npz") as d:
            score = assess(d["cubes"][:,0],d["contacts"],self.top,self.goal)
        score.update(task=self.instruction,model=self.data["model"],step=self.lane["end_step"],
                     benchmark_completed=self.completed)
        (self.base/"score.json").write_text(json.dumps(score,ensure_ascii=False,indent=2))
        print("SCORE",score,flush=True)
        return score


def reference(session):
    """Deterministic RGB-D reference for physically validating both orders, outside model runs."""
    r = Robot(session.dispatch)

    def go(xy,z):
        reached = r.goto([*xy,z],pitch=90,yaw=0)
        if not reached.ok:
            raise RuntimeError(repr(reached))
    def transfer(color,dest,z):
        a = session.xy[color]
        go(a,1.015)
        go(a,.852)
        r.gripper(.53)
        go(a,1.015)
        go(dest,1.015)
        go(dest,z)
        r.gripper("open")
        go(dest,1.015)

    if not session.goal:
        top,bottom = order(session.instruction)
        transfer(top,session.xy[bottom],.935)
    else:
        for color in sorted(NAMES,key=lambda c:c==session.top):
            dest = session.goal.centers[NAMES.index(color)].tolist()
            transfer(color,dest,.935 if color==session.top else .855)


def run(opts):
    vision.build()
    opts.model = {"reference":"RGB-D reference","4b":"Fast-RUA-4B-SFT","27b":"Fast-RUA-27B-RL"}[opts.policy]
    if opts.dflash_port:
        opts.model += " DFlash2"
    opts.scene = 1
    with ExitStack() as stack:
        model = sam = None
        if opts.policy!="reference":
            if not opts.dflash_port:
                from harness_model import Model
                model = hs.RemoteModel(stack,opts.ssh,opts.gpu) if opts.ssh else Model(hs.WORK/"model")
            sam = hs.Sam()
        for n,(text,goal) in enumerate(opts.jobs):
            top = goal.top if goal else order(text)[0]
            key = goal.key if goal else ("yellow" if top=="黄" else "blue")
            seed = opts.seed+(0 if opts.same_start else n)
            if getattr(opts,"count",None):
                key = f"{seed:04d}-{key}"
            base = opts.out/key
            base.mkdir(parents=True)
            task = dict(name="stack" if top else "split",task=text,title=text)
            print("BEGIN",base,text,flush=True)
            with subprocess.Popen(["bash","fast_rua_c6/plan.sh","--tcp"],cwd=simulator.ROOT,
                                  stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as worker:
                s = BlockSession(base,worker,sam,opts,task)
                s.top,s.goal = top,goal
                if goal:
                    s.data.update(seed=seed,starts=starts(seed),zones=ZONES)
                if opts.policy=="reference":
                    try:
                        s.open(None,None,None)
                        reference(s)
                    finally:
                        s.conclude(60)
                    s.lane["status"] = "goal_complete" if s.completed else "reference_end"
                    s.save()
                else:
                    hs.write_prompt(base)
                    prompt = base/"prompt/system_prompt.md"
                    prompt.write_text(prompt.read_text().replace("Soft objects compress.","Both cubes are rigid."))
                    settings = episode.Settings(model=opts.model,api_key_file="",depth=True,ladder=False,
                        max_turns=opts.turns,images_max=8,images_low=6,max_tokens=1024)
                    ep = episode.Episode(s,settings,base/"official")
                    def gateway(*args,**kwargs):
                        if opts.dflash_port:
                            return hs.DFlashGateway(s,opts.dflash_port)
                        return hs.Gateway(s,model)
                    with patch.object(episode,"Gateway",gateway), \
                         patch.dict(os.environ,OPENAI_API_KEY="offline"):
                        ep.run()
                    if ep.errors or not (base/"score.json").exists():
                        raise RuntimeError(f"Check {ep.rec.dir}: {ep.errors}")
                    s.lane["status"] = ep.end
                    s.save()


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    p.add_argument("--task",action="append",help="可重复指定，默认测试四种叠放和两种分放")
    p.add_argument("--policy",choices=["reference","4b","27b"],default="4b")
    backend = p.add_mutually_exclusive_group()
    backend.add_argument("--ssh")
    backend.add_argument("--dflash-port",type=int,help="本机 SSH 转发的 Fast-RUA vLLM 端口")
    p.add_argument("--gpu",type=int,choices=(0,1))
    p.add_argument("--seed",type=int,default=int.from_bytes(os.urandom(4),"little"),
                   help="首条摆位的随机种子，默认随机生成，后续逐条加一")
    p.add_argument("--same-start",action="store_true",help="本轮所有目标使用同一随机摆位")
    p.add_argument("--count",type=int,help="按六条默认指令循环，每个种子只跑一次")
    p.add_argument("--fixed",action="store_true",help="Original two tasks at fixed positions")
    p.add_argument("--steps",type=int,default=2400)
    p.add_argument("--turns",type=int,default=18)
    opts = p.parse_args()
    opts.out = opts.out.resolve()
    if (opts.policy=="27b")!=bool(opts.ssh or opts.dflash_port):
        p.error("27b requires --ssh HOST or --dflash-port PORT, other policies use neither")
    if opts.dflash_port is not None and not (1<=opts.dflash_port<=65535 and os.getenv("VLLM_API_KEY")):
        p.error("Provide a valid port and set VLLM_API_KEY")
    if opts.steps<32 or opts.steps%16 or opts.turns<1:
        p.error("Steps must be a multiple of 16 and turns positive")
    tasks = opts.task or (DEFAULTS if opts.fixed else PROMPTS)
    opts.jobs = []
    keys = set()
    for text in tasks:
        try:
            key = order(text)
            goal = None
        except ValueError:
            if opts.fixed:
                p.error("--fixed requires a stack instruction without a zone")
            try:
                key = goal = goal_of(text)
            except ValueError as error:
                p.error(str(error))
        if key in keys:
            p.error("Choose at most one prompt per goal")
        keys.add(key)
        opts.jobs.append((text,goal))
    if opts.seed<0:
        p.error("Seed must be nonnegative")
    if opts.count is not None:
        if opts.count<1 or opts.same_start or opts.fixed or opts.task:
            p.error("--count needs a positive count with the default randomized tasks")
        opts.jobs = [opts.jobs[i%len(opts.jobs)] for i in range(opts.count)]
    run(opts)
