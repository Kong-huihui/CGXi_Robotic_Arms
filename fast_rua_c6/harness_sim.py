"""Official Fast-RUA session and sandbox connected only to a C6 PhysX scene."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
from queue import Queue
import re
import shutil
import subprocess
from contextlib import ExitStack
from threading import Thread
from unittest.mock import patch

import numpy as np
from PIL import Image
from rua_harness.benches import results as R
from rua_harness.benches.armhost import ArmHost, point_of
from rua_harness.benches.pose import rotation_of, turn_deg
from rua_harness.kernel.host import CallFailed
from rua_harness.runtime import episode
from rua_harness.runtime.llm import Gateway as ChatGateway, Reply
from rua_harness.runtime.session import Session
from rua_harness.vision.rgbd import DepthScene

from harness_vision import Sam, WORK, NAMES, compile_renderer, render
from inference_hosts import simulation_server
import motion_api
import motion_sim
import motion_score
import simulator


class RemoteModel:
    """One resident model over SSH. Only simulated conversation turns go over the pipe."""
    def __init__(self,stack,host,gpu):
        if not re.fullmatch(r"[\w.@-]+",host) or host.startswith("-"):
            raise ValueError("Expected an SSH host")
        server = simulation_server(host)
        if gpu is None:
            gpu = server.gpu
        command = (
            f'cd {server.root} && test "$(pwd -P)" = {server.root} && '
            'test -s rua/model/model-00001-of-00002.safetensors && '
            'test -s rua/model/model-00002-of-00002.safetensors && '
            f'test "$(nvidia-smi -i {gpu} --query-gpu=memory.free --format=csv,noheader,nounits)" -gt 68000 && '
            f'exec env CUDA_VISIBLE_DEVICES={gpu} ./server.sh env PYTHONPATH="$PWD/rua/deps" '
            'TOKENIZERS_PARALLELISM=false python -Bu rua/harness_model.py rua/model')
        self.proc = stack.enter_context(subprocess.Popen(
            ["ssh","-T","-oBatchMode=yes","-oUpdateHostKeys=no","-oServerAliveInterval=20",host,command],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True))
        print("Remote inference",self.read()["ready"],flush=True)

    def read(self):
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("Remote model unavailable. Check weights, GPU and SSH.")
        return json.loads(line)

    def __call__(self,messages,tools,max_tokens):
        payload = dict(messages=messages,tools=tools,max_tokens=max_tokens)
        self.proc.stdin.write(json.dumps(payload,allow_nan=False)+"\n")
        self.proc.stdin.flush()
        return self.read()


def parse(raw):
    text = raw.split("<tool_call>")[0].split("<|im_end|>")[0].strip()
    calls = []
    for name,body in re.findall(r"<function=(\w+)>(.*?)</function>",raw,re.S):
        args = {k:v.strip("\n") for k,v in re.findall(r"<parameter=(\w+)>(.*?)</parameter>",body,re.S)}
        calls.append({"function":{"name":name,"arguments":json.dumps(args)}})
    return text,calls


class Gateway:
    def __init__(self,session,model):
        self.s,self.model = session,model

    def settings(self):
        return {"transport":"transformers-bf16","do_sample":False,"enable_thinking":False}

    def close(self):
        pass

    def ask(self,messages,tools,**unused):
        out = self.model(messages,tools,1024)
        print("MODEL",self.s.step,out["raw"],flush=True)
        text,calls = parse(out["raw"])
        record_turn(self.s,out)
        return Reply(text,calls,"tool_calls" if calls else "stop",
                     {"prompt":out["prompt_tokens"],"completion":out["tokens"]},seconds=out["seconds"])


def record_turn(session,out):
    turns = session.lane["turns"]
    name = f"turn_{len(turns)+1:02}.png"
    Image.fromarray(np.vstack(list(session.frames().values()))).save(session.base/name)
    turns.append(dict(step=session.step,image=name,prompt=session.instruction,**out))
    session.save()


class DFlashClient(ChatGateway):
    """Use the upstream tool-call client over a loopback SSH forward."""
    def __init__(self,port,model="fast-rua-qwen27b-dflash"):
        super().__init__(f"http://127.0.0.1:{port}/v1",os.environ["VLLM_API_KEY"],
                         model,reasoning_effort=None,
                         max_tokens=1024,retries=1,stream=False)
        # Uvicorn and httpx both expire idle connections at 5 s. Use a fresh
        # HTTP connection per turn over the existing SSH tunnel. Gateway retries
        # only the inference request, before any returned tool calls run.
        self._http.headers["Connection"] = "close"

    def body(self,messages,tools):
        return dict(super().body(messages,tools),temperature=0.0,top_p=1.0,
                    chat_template_kwargs={"enable_thinking":False})


class DFlashGateway(DFlashClient):
    def __init__(self,session,port):
        super().__init__(port)
        self.s = session

    def ask(self,messages,tools,**kwargs):
        reply = super().ask(messages,tools,**kwargs)
        raw = json.dumps(reply.raw_message,ensure_ascii=False)
        print("MODEL",self.s.step,round(reply.seconds,3),raw,flush=True)
        record_turn(self.s,dict(raw=raw,prompt_tokens=reply.usage["prompt"],
                    tokens=reply.usage["completion"],cached_tokens=reply.usage["cached"],
                    seconds=reply.seconds))
        return reply


def write_prompt(base):
    # Keep the official cell protocol and API table. Replace Franka mechanics with C6 facts.
    source = WORK/"upstream/harness/prompts/robolab/system_prompt.md"
    lines = source.read_text().splitlines()
    assert lines[87].startswith("# 3.") and "robot.gripper" in lines[98]
    header = "\n".join(lines[:22]).replace("Franka arm with a Robotiq 2F-85","C6 arm with a parallel")
    api = "\n".join(lines[87:124]).replace("8.5 cm","14.5 cm").replace("or 1/0","or fraction 1..0")
    api = api.replace("360, 640","528, 896")
    api = re.sub(r"If the hand is well below.*?vertical lift\.","The path is straight.",api)
    api = api.replace("'z', '-z'","'z'")
    world = """
# 2. The world and the robot
Only the right C6 moves. Isaac Sim world frame, metres and degrees. The tabletop is z=0.800.
Z up. The fixed over_shoulder camera looks toward -Y, image right is -X.
The wrist camera moves with the hand. Pixel (x,y) from top left. Both images are 896 by 528.
The grasp point is the midpoint at the finger tips. Pitch 90 points down, 0 level.
At pitch 90 and yaw 0 the fingers close along Y, yaw 90 closes along X. Roll twists the hand.
Omitted angles and grip retain their last targets. Maximum opening 0.145 m. A numeric opening
is a fraction of this stroke. Soft objects compress. The jaws are position controlled.
"""
    notes = """
# 4. Seeing and measuring
Use short visual phrases for SAM3. Measurements are estimates from visible surfaces only.
Print what you measured. A Thing has .center, .size and .grip_yaw. Look again after contact.
# 5. Moving
goto and arc accept speed in m/s (0.01 to 0.30, default 0.08) and dry_run=True for IK preview.
An infeasible path consumes no steps. Inspect .ok and .why. Read robot.state() for feedback.
# 6. Budget
20 steps per second, motion includes acceleration and settling. A full jaw stroke takes about
250 steps. Time stands still between calls. Use finish when done. The physics judge runs afterwards.
"""
    (base/"prompt").mkdir()
    (base/"prompt/system_prompt.md").write_text("\n".join([header,world,api,notes,*lines[-5:]]))


class Host(ArmHost):
    cams = NAMES
    aliases = {"beam":"over_shoulder"}
    finger_stroke_m = .145

    def views(self,cams=None):
        s = self.session
        if self._views is None or self._views[0]!=s.step:
            self._views = (s.step,render(s.obs,s.case["face"],s.step))
        return self._views[1]

    def _tcp(self):
        return np.array(self.session.state["xyz"])

    def _task(self):
        s = self.session
        return R.TaskInfo(s.instruction,s.step,s.step_limit,tuple(s.calib["home"]),(90.,0.,0.))

    def _state(self):
        s = self.session
        xyz = self._tcp()
        w = s.state["gap_mm"]/1000
        goal = s.last[-1]/1000
        angles = tuple(s.state["angles"])
        return R.Status(s.step,s.step_limit,tuple(xyz.tolist()),angles,w/.145,w,goal/.145,
                        bool(w>goal+.003),float(np.linalg.norm(xyz-s.calib["home"])*1000),
                        float(np.linalg.norm(np.subtract(angles,[90,0,0]))))


class C6(Session):
    bench = "c6"
    host_type = Host
    proxy = "rua_harness.real.franka.robolab_proxy"

    def __init__(self,base,worker,sam,opts,task):
        super().__init__(dict(task_name=task["name"],eval_seed=0,layout=opts.scene))
        self.base,self.worker,self.sam = base,worker,sam
        self.calib = motion_sim.receive(worker)
        self.case = simulator.CASES[opts.scene-1]
        self.lane = dict(**task,turns=[],motions=[],status="running",model=opts.model)
        self.data = dict(lanes=[self.lane],calibration=self.calib,simulation_only=True,harness=True,
                         model=opts.model,limit=opts.steps,max_turns=opts.turns,
                         physics_hz=240,control_hz=20,render_hz=60)
        self.qin,self.qout = Queue(),Queue()
        self.last,self.angles = motion_sim.HOME.copy(),[90.,0.,0.]
        self.clock = 0
        self.obs = None
        self.host = None

    def save(self):
        (self.base/"episode.json").write_text(json.dumps(self.data,indent=2,ensure_ascii=False,allow_nan=False))

    def prompt_folder(self):
        return str(self.base/"prompt")

    @property
    def step(self):
        return self.clock

    @property
    def step_limit(self):
        return self.data["limit"]

    @property
    def over(self):
        return self.clock>=self.step_limit-16

    @property
    def verdict(self):
        return None

    def over_text(self):
        return "The motion budget ended."

    @property
    def instruction(self):
        return self.lane["task"]

    def card(self,settings):
        return f"Task: {self.instruction}\nBudget: {self.step_limit} steps. {self.host._state()}",self.info

    def frames(self):
        return self.host.pictures()

    def start_pictures(self):
        return list(self.frames().items())

    def tools(self):
        tools = deepcopy(super().tools())
        tools[-1]["function"]["description"] = "End the simulation when done or stuck. Summarize the outcome."
        tools[-1]["function"]["parameters"]["properties"]["status"]["enum"].append("done")
        return tools

    def nudge_text(self):
        return "Use python to continue or finish to conclude."

    def stream(self):
        def exchange(step,obs):
            self.qout.put((step,{k:obs[k] for k in obs.files}))
            return self.qin.get(timeout=890)
        try:
            folder = simulator.stream(self.base,self.base/"scenes/closed_loop.py",self.step_limit,1,exchange)
            for name in ("contacts.json","results.npz"):
                shutil.copyfile(folder/name,self.base/name)
            self.qout.put((self.step_limit,None))
        except BaseException as e:
            self.qout.put(e)

    def advance(self,packet=None):
        if packet is not None:
            self.qin.put(packet[None])
        value = self.qout.get(timeout=240)
        if isinstance(value,BaseException):
            self.obs = None
            raise value
        self.clock,self.obs = value
        if self.obs is not None:
            self.state = motion_sim.measured(self.obs,0,self.calib,self.angles)

    def prepare_scene(self):
        scenes = self.base/"scenes"
        scenes.mkdir()
        name = self.case["scene"]
        shutil.copyfile(simulator.SCENES/name,scenes/name)
        src = (simulator.SCENES/"closed_loop.py").read_text()
        (scenes/"closed_loop.py").write_text(src.replace("monotonic()-wait>180","monotonic()-wait>900"))
        layout = dict(simulator.LAYOUT,cases=[self.case])
        (scenes/"layout.json").write_text(json.dumps(layout))

    def open(self,settings,rec,attach):
        self.prepare_scene()
        Thread(target=self.stream,daemon=True).start()
        self.advance()
        self.host = self.host_type(self,dict(start=dict(tcp=np.eye(4))),log=rec.event if rec else None,attach=attach)
        if self.sam is None:
            return
        self.host.scene = DepthScene("",cams=list(NAMES),client=self.sam,log=rec.event,
                                      check_cam=self.host.check_cam)
        self.host.scene.bind(self.host.views,hand=self.host._tcp)
        self.perception = True

    def dispatch(self,name,args,kwargs):
        if name not in motion_api.MOTION:
            return self.host.dispatch(name,args,kwargs)
        cmd = motion_api._dispatch(name,args,kwargs)
        for key in ("xyz","center","by"):
            if cmd.get(key) is not None:
                cmd[key] = point_of(cmd[key]).tolist()
        cmd = json.loads(json.dumps(cmd,default=lambda x:x.tolist(),allow_nan=False))
        params = ", ".join(f"{k}={v!r}" for k,v in cmd.items() if k!="name" and v is not None and v is not False)
        log = dict(name=name,turn=len(self.lane["turns"]),step=self.step,code=f"robot.{name}({params})")
        self.lane["motions"].append(log)
        res = motion_sim.compile_one(self.worker,cmd,self.last,self.state["xyz"],self.angles,
                                     self.step_limit-self.step-20)
        before = self.step
        dry = bool(cmd.get("dry_run"))
        error = res.get("error","")
        if error:
            if res.get("feasible_pitch"):
                error += f" Feasible pitch: {res['feasible_pitch']}"
            log.update(error=error)
            print("IK",error,flush=True)
        elif not dry:
            path = np.asarray(res["points"])
            self.last,self.angles = path[-1].tolist(),res["angles"]
            span = (len(path)+19)//16*16
            path = np.pad(path,((0,span-len(path)),(0,0)),mode="edge")
            for packet in path.reshape(-1,16,7):
                self.advance(packet)
            log.update(at=res["at"],angles=self.angles,actual=self.state,end=self.step,samples=len(res["points"]),
                       requested_gap_mm=self.last[-1],ik_error_mm=res.get("ik_error_mm",0))
            print("MOVED",self.step,name,self.state,flush=True)
        else:
            log.update(preflight=True)
        self.save()
        st = self.host._state()
        steps = self.step-before
        if name in ("goto","arc"):
            target = tuple(res.get("at",cmd.get("xyz") or st.at))
            err = 0. if dry else float(np.linalg.norm(np.subtract(st.at,target))*1000)
            angles = tuple(res.get("angles",st.angles))
            degrees = 0. if dry else turn_deg(rotation_of(*angles),rotation_of(*st.angles))
            reached = not error and err<=10 and degrees<=5
            return R.Move(reached,steps>0,target,angles,st.at,st.angles,
                          steps=steps,err_mm=err,err_deg=degrees,why=error,dry_run=dry,steps_left=st.steps_left)
        if error:
            raise CallFailed("ValueError",error)
        if name=="gripper":
            return R.Grip(st.gripper,st.width_m,st.holding,st.goal,steps,st.steps_left)
        if name=="home":
            return R.Homing(st.home_mm,st.home_deg,steps,steps_left=st.steps_left)
        return R.Waited(steps,.05,st.steps_left)

    def score(self):
        return motion_score.score(self.base)[0][0]

    def conclude(self,timeout_s):
        if self.host is not None and self.host.scene is not None:
            self.host.scene.close()
        self.lane.update(end_step=self.step,status="time_limit" if self.over else "ended")
        self.save()
        if self.obs is None:
            return None
        while self.clock<self.step_limit:
            self.advance(np.tile(self.last,(16,1)))
        score = self.score()
        return dict(success=score["ok"],step=self.lane["end_step"],step_limit=self.step_limit,note=score["note"])


def run(opts):
    base = opts.out.resolve()
    base.mkdir(exist_ok=True,parents=True)
    compile_renderer()
    write_prompt(base)
    tasks = json.loads(Path(__file__).with_name("motion_tasks.json").read_text())
    task = tasks[-1]
    if opts.task:
        task = next((t for t in tasks if t["task"]==opts.task),
                    dict(name="custom",task=opts.task,title="自定义指令"))
    from harness_model import Model
    with ExitStack() as stack:
        model = RemoteModel(stack,opts.ssh,opts.gpu) if opts.ssh else Model(WORK/"model")
        sam = Sam()
        worker = stack.enter_context(subprocess.Popen(["bash","fast_rua_c6/plan.sh","--tcp"],cwd=simulator.ROOT,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True))
        s = C6(base,worker,sam,opts,task)
        settings = episode.Settings(model=opts.model,api_key_file="",depth=True,ladder=False,
                                    max_turns=opts.turns,images_max=8,images_low=6,max_tokens=1024)
        ep = episode.Episode(s,settings,base/"official")
        with patch.object(episode,"Gateway",lambda *a,**kw:Gateway(s,model)), \
             patch.dict(os.environ,OPENAI_API_KEY="offline"):
            ep.run()
        print(ep.end,ep.errors,ep.rec.dir,flush=True)
        if ep.errors or not (base/"scores.json").exists():
            raise RuntimeError("Check the official trace")
        s.lane["status"] = ep.end
        s.save()
        motion_score.score(base)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out",type=Path)
    parser.add_argument("--scene",type=int,choices=range(1,5),default=1)
    parser.add_argument("--steps",type=int,default=1600)
    parser.add_argument("--turns",type=int,default=20)
    parser.add_argument("--task")
    parser.add_argument("--ssh",help="SSH host for Fast-RUA-27B-RL (simulation only)")
    parser.add_argument("--gpu",type=int,choices=(0,1))
    args = parser.parse_args()
    args.model = "Fast-RUA-27B-RL" if args.ssh else "Fast-RUA-4B-SFT"
    if args.steps<32 or args.steps%16 or args.turns<1:
        parser.error("Use a multiple of 16 steps and at least one turn")
    run(args)
