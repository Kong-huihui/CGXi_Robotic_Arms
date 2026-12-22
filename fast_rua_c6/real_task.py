"""Language-to-transfer loop for the real C6 hard-cube test workcell."""
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
from threading import Condition, Event, Lock, Thread
import time
import urllib.request
import numpy as np
from PIL import Image
import pyrealsense2 as rs

from real_scene import localize, TRAY_XY
from rs_stream import camera_error, open_stream

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'fast_rua_c6'
WORK=ROOT/'.isaacsim-local/check'
PYTHON=sys.executable
stop=Event()
lock=Lock()
frame_ready=Condition(lock)
requested_frames=set()
output=Lock()
frames={}
active_job=None

TOOLS=[{"type":"function","function":{"name":"transfer","description":"Pick an observed 80 mm cube and place it on the tray or another cube. One transfer at a time.","parameters":{"type":"object","properties":{"block":{"type":"string","enum":["yellow","blue"]},"support":{"type":"string","enum":["gray_tray","yellow","blue"]},"pitch_deg":{"type":"number"},"carry_z_mm":{"type":"number"}},"required":["block","support","pitch_deg","carry_z_mm"]}}},
       {"type":"function","function":{"name":"stop","description":"Report task finished or unable to continue.","parameters":{"type":"object","properties":{"reason":{"type":"string"}},"required":["reason"]}}}]


def emit(**message):
    with output:
        print(json.dumps(message,ensure_ascii=False),flush=True)


def camera(name, serial, depth_enabled):
    def retry(attempt,error):
        emit(event="phase",text=f"{camera_error(name,serial,error)}。启动重连 {attempt}/2")

    pipeline=None
    try:
        pipeline=open_stream(serial,depth_enabled,stop,retry)
        if pipeline is None:
            return
        align=rs.align(rs.stream.color) if depth_enabled else None
        count=19
        while not stop.is_set():
            packet=pipeline.wait_for_frames(2200)
            # Timestamp receipt before alignment and JPEG work can cross a motion boundary.
            now=time.monotonic()
            count+=1
            if count%5:
                with lock:
                    if name not in requested_frames:
                        continue
            if align:
                packet=align.process(packet)
            color=packet.get_color_frame()
            image=np.asanyarray(color.get_data()).copy()
            lens=color.profile.as_video_stream_profile().get_intrinsics()
            depth=None
            if align:
                f=packet.get_depth_frame()
                depth=np.asanyarray(f.get_data()).astype(float)*(f.get_units()*1000)
                depth[depth==0]=np.nan
            intr={"fx":lens.fx,"fy":lens.fy,"cx":lens.ppx,"cy":lens.ppy,"coefficients":list(lens.coeffs)}
            buffer=BytesIO()
            Image.fromarray(image).save(buffer,format="JPEG",quality=92)
            jpeg=base64.b64encode(buffer.getvalue()).decode()
            with frame_ready:
                frames[name]={"rgb":image,"depth":depth,"lens":intr,"jpeg":jpeg,"time":now}
                requested_frames.discard(name)
                frame_ready.notify_all()
            emit(camera=name,jpeg=jpeg,time=now)
    except Exception as error:
        # A running episode must not continue on a reconnected or stale view.
        stop.set()
        with frame_ready:
            frames.pop(name,None)
            frame_ready.notify_all()
        emit(event="error",text=camera_error(name,serial,error))
    finally:
        if pipeline is not None:
            try:
                pipeline.stop()
            except RuntimeError as error:
                emit(event="progress",text=camera_error(name,serial,error))


def snapshot(after=0.):
    """Wake on both new RGB-D frames, including between regular preview ticks."""
    with frame_ready:
        while not stop.is_set():
            now = time.monotonic()
            missing = {name for name in ("beam", "wrist")
                       if name not in frames or frames[name]["time"] < after
                       or now - frames[name]["time"] >= 2}
            if not missing:
                return dict(frames)
            requested_frames.update(missing)
            frame_ready.wait(.05)
    raise InterruptedError()


def run_child(args, env, *, motion=False):
    global active_job
    if stop.is_set():
        raise InterruptedError()
    p=subprocess.Popen(args,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    # A blocking line reader must not delay a requested stop.
    recent=[]
    def read():
        log=active_job/"process.log" if active_job else None
        with (log.open("a",buffering=1) if log is not None else open(os.devnull,"w")) as stream:
            for line in p.stdout:
                stream.write(line)
                recent.append(line.rstrip())
                if len(recent)>16:
                    recent.pop(0)
                emit(event="progress",text=line.rstrip())
    thread=Thread(target=read,daemon=True)
    thread.start()
    while p.poll() is None:
        if stop.is_set():
            if motion:
                (active_job/"stop.request").touch()
            else:
                p.send_signal(signal.SIGINT)
            p.wait()
            raise InterruptedError()
        stop.wait(.1)
    thread.join()
    if p.returncode:
        raise RuntimeError(f"控制步骤退出，代码 {p.returncode}\n"+"\n".join(recent[-8:]))


def create_job():
    path=Path(tempfile.mkdtemp(prefix="rua-console.",dir=WORK))
    for sub in ("one","ipc"):
        (path/sub).mkdir()
    for src,dst in (("real_arm.sh","arm.sh"),("real_arm.py","arm.py"),
                    ("real_status.py","status.py"),("real_plan.py","way.py"),
                    ("real_plan.sh","way.sh")):
        shutil.copyfile(BASE/src,path/dst)
    return path


def ask(prompt, observed, scene, history, tip):
    system=("你是 Fast-RUA 27B 机械臂规划器。用户可以用任意自然语言描述任务。"
            "根据当前双相机图像和以下实测工作台坐标，每轮调用一个 transfer 工具或 stop。"
            "工具可抓取黄色、蓝色 80mm 硬方块，并放到灰盒或另一方块。"
            "工作台高800mm。灰盒中心(412,-351)，单位毫米。90度为竖直下探。"
            "灰盒较远，可行搬运姿态通常约60度、指尖高度955mm；叠放通常55度、高度976mm。"
            "请根据现场图像和任务决定动作；已经完成时调用stop。"
            "不支持的目标请说明，不能把缺少的物体坐标猜出来。")
    state=json.dumps({"blocks":scene,"tip_mm":tip},ensure_ascii=False)
    content=[{"type":"text","text":prompt+"\n当前实测 "+state+"\n动作历史 "+json.dumps(history,ensure_ascii=False)}]
    for name in ("beam","wrist"):
        content.append({"type":"text","text":name})
        content.append({"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+observed[name]["jpeg"]}})
    body={"model":"fast-rua-qwen27b-dflash","messages":[{"role":"system","content":system},{"role":"user","content":content}],
          "tools":TOOLS,"tool_choice":"auto","temperature":0,"max_tokens":1024,"stream":False,
          "chat_template_kwargs":{"enable_thinking":False}}
    endpoint=os.environ["RUA_ENDPOINT"]
    req=urllib.request.Request(endpoint+"/v1/chat/completions",data=json.dumps(body).encode(),
                               headers={"Content-Type":"application/json","Authorization":"Bearer "+os.environ["VLLM_API_KEY"]})
    start=time.monotonic()
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=75) as response:
        message=json.load(response)["choices"][0]["message"]
    emit(event="decision",text=json.dumps(message,ensure_ascii=False),seconds=round(time.monotonic()-start,2))
    calls=message.get("tool_calls") or []
    if not calls:
        return "stop",{"reason":message.get("content") or "模型没有给出动作"}
    if len(calls)!=1:
        raise ValueError("需要模型返回一条可执行动作")
    function=calls[0]["function"]
    return function["name"],json.loads(function["arguments"])


def configuration(args,scene,tip):
    block=args["block"];support=args["support"]
    if block not in ("yellow","blue") or support not in ("gray_tray","yellow","blue") or block==support:
        raise ValueError("无法执行该抓放对象或目标")
    source=scene[block]
    target=TRAY_XY.tolist() if support=="gray_tray" else scene[support]["xy"]
    floor=805 if support=="gray_tray" else scene[support]["top_mm"]
    pitch=float(args["pitch_deg"]);carry=float(args["carry_z_mm"])
    # The current transfer generator retains the same jaw orientation during
    # transport. Its geometry and physical replay evaluate the actual scene.
    values=np.array([pitch,carry,*source["xy"],*target],dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("无效规划参数")
    actual=[[ *scene[name]["xy"],0,scene[name]["top_mm"]-40] for name in ("yellow","blue")]
    return {"tray":target,"actualtray":TRAY_XY.tolist(),"actual":actual,
            "target":0 if block=="yellow" else 1,
            "tx":[{"xy":source["xy"],"height":source["top_mm"]-28,
                   "pitch":pitch,"carry":carry,"release":floor+55,
                   "park":[float(tip[0]),float(tip[1])],"park_z":998}]}


def transfer(job,config,env):
    (job/"one/config.json").write_text(json.dumps(config))
    env=dict(env,ROOT=str(ROOT),J=str(job),CASE="one")
    run_child(["bash",str(job/"way.sh"),"--tcp"],env)
    run_child([PYTHON,"-Bu",str(BASE/"real_replay.py"),str(job/"one")],env)
    run_child(["bash",str(job/"arm.sh"),"mock"],env)
    run_child(["bash",str(job/"arm.sh"),"check"],env)
    files=("arm.py","arm.sh","one/planned.json","one/results.npz","one/tray.json","status/state.json","mock/result.json","check/result.json")
    import hashlib
    (job/"verified").write_text("".join(f"{hashlib.sha256((job/n).read_bytes()).hexdigest()}  {n}\n" for n in files))
    emit(event="phase",text="执行真机抓放")
    run_child(["bash",str(job/"arm.sh"),"move"],env,motion=True)


def main(prompt):
    global active_job
    workers=[Thread(target=camera,args=("beam","262422302578",True),daemon=True),
             Thread(target=camera,args=("wrist","262422303690",False),daemon=True)]
    for t in workers:t.start()
    env=os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"]="1"
    workspace=ROOT/".isaacsim-local/fast-rua"
    env["PYTHONPATH"]=os.pathsep.join([str(ROOT),str(BASE),str(workspace/"deps"),
                                         str(workspace/"upstream/harness/src"),env.get("PYTHONPATH","")])
    env["XDG_CACHE_HOME"]=str(workspace/"cache")
    env["TMPDIR"]=str(workspace/"tmp")
    env["FAST_RUA_WORK"]=str(workspace)
    env["OPENBLAS_NUM_THREADS"]="1"
    env["OMP_NUM_THREADS"]="4"
    history=[]
    try:
        while not stop.is_set():
            job=create_job();active_job=job
            run_child(["bash",str(job/"arm.sh"),"status"],env)
            _,_,_,tip=json.loads((job/"status/state.json").read_text())
            snap=snapshot();beam=snap["beam"]
            scene=localize(beam["rgb"],beam["depth"],beam["lens"])
            emit(event="scene",text=json.dumps(scene,ensure_ascii=False))
            action,args=ask(prompt,snap,scene,history,tip)
            if stop.is_set():
                break
            if action=="stop":
                emit(event="done",text=args.get("reason","模型结束任务"));break
            if action!="transfer":
                raise ValueError("未知动作工具")
            config=configuration(args,scene,tip)
            emit(event="phase",text=f"规划 {args['block']} → {args['support']}")
            transfer(job,config,env)
            history.append({"action":args,"result":"控制程序已完成，下一轮视觉确认"})
        else:
            emit(event="done",text="已停止")
    except InterruptedError:
        emit(event="done",text="已停止并结束执行")
    except Exception as error:
        emit(event="error",text=str(error))
        sys.exit(1)
    finally:
        stop.set()
        for t in workers:t.join(timeout=3)


if __name__=="__main__":
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    signal.signal(signal.SIGINT,lambda *_:stop.set())
    prompt=sys.stdin.readline().strip()
    Thread(target=lambda: (sys.stdin.read(),stop.set()),daemon=True).start()
    main(prompt)
