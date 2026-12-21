"""Private local RGB frames with a short in-memory history for grip fault review."""
import os,sys,time,struct,json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
import numpy as np
import pyrealsense2 as rs
from PIL import Image
import signal
import sigrec
from grip_review import History, save_review
job=Path(sys.argv[1])
ipc=job/'ipc'
histories={key: History(job) for key in ('beam', 'right_wrist')}
stop=Event()
def terminate(*_):
    stop.set()
    (ipc / 'camera.failed').write_text("SIGTERM")
    raise SystemExit(143)
signal.signal(signal.SIGTERM, terminate)
sigrec.install(job / 'eyes.signal')
ctx=rs.context()
def camera(item):
    key,serial=item
    pipe=rs.pipeline(ctx)
    cfg=rs.config()
    cfg.enable_device(serial)
    cfg.enable_stream(rs.stream.color,848,480,rs.format.rgb8,30)
    prof=pipe.start(cfg)
    try:
        assert len(prof.get_streams())==1 and prof.get_device().get_info(rs.camera_info.serial_number)==serial
        n=0
        while not (ipc/'quit').exists() and not stop.is_set():
            frame=pipe.wait_for_frames(2200).get_color_frame()
            n+=1
            if n<30:continue
            clock=time.monotonic()
            t=frame.get_timestamp()/1000 + (clock-time.time())
            assert frame.get_frame_timestamp_domain()==rs.timestamp_domain.global_time
            a=np.asanyarray(frame.get_data())[::2,::2].copy()
            assert a.shape==(240,424,3)
            tmp=ipc/(key+'.tmp')
            seq=frame.get_frame_number()
            tmp.write_bytes(struct.pack('<Qdd',seq,clock,t)+a.tobytes())
            tmp.replace(ipc/(key+'.rgb'))
            if n%3==0:
                histories[key].observe(seq,t,a)
            if n%6==0:
                Image.fromarray(a).save(job/(key+'.new'),format='PNG')
                (job/(key+'.new')).replace(job/(key+'.png'))
    except BaseException as e:
        (ipc/'camera.failed').write_text(repr(e))
        raise
    finally:
        stop.set()
        pipe.stop()
with ThreadPoolExecutor(2) as pool:
    list(pool.map(camera, [('beam','BEAM_CAMERA_SERIAL'),('right_wrist','WRIST_CAMERA_SERIAL')]))
try:
    save_review(job, histories)
except Exception as exc:
    print("Grip review unavailable", repr(exc), file=sys.stderr)

