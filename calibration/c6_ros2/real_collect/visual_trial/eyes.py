"""D455 pair. Physical timestamps and receipt times are retained separately."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time,json,os,sys
import pyrealsense2 as rs
import numpy as np
from PIL import Image
root=Path(sys.argv[1]).resolve()
sensors={'beam':'BEAM_CAMERA_SERIAL','right_wrist':'WRIST_CAMERA_SERIAL'}
def atom(p,s):
    tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(s)
    tmp.replace(p)
def photo(name,a):
    p=root/(name+'.png')
    tmp=p.with_suffix('.new')
    Image.fromarray(a).save(tmp,format='PNG')
    tmp.replace(p)
ctx=rs.context()
def start(name):
    pipe=rs.pipeline(ctx)
    config=rs.config()
    config.enable_device(sensors[name])
    w,h=(848,480)
    config.enable_stream(rs.stream.color,w,h,rs.format.rgb8,30)
    prof=pipe.start(config)
    assert prof.get_device().get_info(rs.camera_info.serial_number)==sensors[name]
    return pipe
from tracker import Tracker,wrist,HeldView
from rgb import Recorder
record=(root/'request.json').exists() and json.loads((root/'request.json').read_text()).get('episode')
ready={k:Event() for k in sensors}
done=Event()
def see(name):
    pipe=None
    video=None
    count=0
    held=None
    watch_file=root/'move/regrip_watch.json'
    try:
        tr=Tracker() if name=='beam' else None
        pipe=start(name)
        if record:video=Recorder(root,name,sensors[name])
        while not done.is_set() and not (root/'camera.end').exists():
            f=pipe.wait_for_frames(2200).get_color_frame()
            now=time.monotonic()
            wall=time.time()
            t=now-wall+f.get_timestamp()*.001
            count+=1
            if count<30:continue
            assert str(f.get_frame_timestamp_domain())=='timestamp_domain.global_time'
            a=np.asanyarray(f.get_data())
            assert a.shape==(480,848,3)
            obj=tr.track(a).tolist() if tr else wrist(a,fingers=True)
            result=dict(t=t,seq=f.get_frame_number(),received=now,feature=obj,computed=time.monotonic())
            if watch_file.exists():
                watch=json.loads(watch_file.read_text())
                if t>watch['since']:
                    if held is None:
                        photo(name+'_held',a)
                        held=HeldView(name,a)
                    result.update(review=watch['id'],matches=held.matches(a))
            atom(root/(name+'.live'),json.dumps(result,allow_nan=False))
            if video:video.frame(a,result['seq'],now,wall,f.get_timestamp())
            if count%9==3:photo(name,a[::2,::2])
            ready[name].set()
    except BaseException:
        (root/'camera.failed').touch()
        raise
    finally:
        done.set()
        if pipe is not None:pipe.stop()
        if video:video.close()
try:
    with ThreadPoolExecutor(2) as pool:
        fs=[pool.submit(see,k) for k in sensors]
        while not done.is_set() and not all(r.is_set() for r in ready.values()):time.sleep(.02)
        if not done.is_set():atom(root/'camera.ready',str(os.getpid()))
        for f in fs:f.result()
finally:
    (root/'camera.ready').unlink(missing_ok=True)
