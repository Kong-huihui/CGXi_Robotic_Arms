"""D455 pair. Physical timestamps and receipt times are retained separately."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_EXCEPTION
from threading import Event
import time,json,os,sys,subprocess,traceback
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
def start(name,scan=False):
    pipe=rs.pipeline(ctx)
    config=rs.config()
    config.enable_device(sensors[name])
    w,h=(848,480) if scan else (424,240)
    config.enable_stream(rs.stream.color,w,h,rs.format.rgb8,30)
    if scan and name=='right_wrist':
        config.enable_stream(rs.stream.depth,424,240,rs.format.z16,30)
    prof=pipe.start(config)
    assert prof.get_device().get_info(rs.camera_info.serial_number)==sensors[name]
    return pipe
def scan(name):
    p=start(name,True)
    try:
        sync=rs.align(rs.stream.color)
        depths=[]
        for i in range(37):
            frames=p.wait_for_frames(2400)
            if i>=21 and name=='right_wrist':
                d=sync.process(frames).get_depth_frame()
                depths.append(np.array(d.get_data(),dtype='f')*(d.get_units()*1000))
        f=frames.get_color_frame()
        photo(name+'_site',np.asanyarray(f.get_data()))
        lens=f.profile.as_video_stream_profile().get_intrinsics()
        (root/(name+'_lens.json')).write_text(json.dumps(dict(sn=sensors[name],fx=lens.fx,fy=lens.fy,cx=lens.ppx,cy=lens.ppy,coefficients=list(lens.coeffs))))
        if depths:
            a=np.stack(depths)
            a[a==0]=np.nan
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore",RuntimeWarning)
                np.save(root/'depth_mm.npy',np.nanmedian(a,axis=0))
    finally:p.stop()
ready={s:Event() for s in sensors}
done=Event()
def record(name):
    p=start(name)
    try:
        folder=root/'raw'
        folder.mkdir(exist_ok=True)
        cmd=['ffmpeg','-nostdin','-v','error','-xerror','-f','rawvideo','-s:v','424x240','-pix_fmt','rgb24','-framerate','30','-i','pipe:0','-an','-c:v','libx264','-pix_fmt','yuv420p','-preset','veryfast','-crf','14','-g','30','-bf','0','-threads','2','-movflags','faststart',str(folder/(name+'.mp4'))]
        n=0
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as enc, (folder/(name+'.jsonl')).open('x',buffering=1) as fp:
            try:
                for _ in range(20):p.wait_for_frames(2200)
                while not done.is_set() and not (root/'camera.end').exists():
                    f=p.wait_for_frames(2200).get_color_frame()
                    received=time.monotonic()
                    wall=time.time()
                    ts=f.get_timestamp()
                    domain=str(f.get_frame_timestamp_domain())
                    arr=np.asanyarray(f.get_data())
                    assert arr.shape==(240,424,3) and arr.dtype==np.uint8
                    enc.stdin.write(arr.tobytes())
                    fp.write(json.dumps(dict(index=n,serial=sensors[name],seq=f.get_frame_number(),received=received,wall=wall,device_ms=ts,domain=domain))+'\n')
                    if n%10==0:photo(name,arr)
                    if n==20:ready[name].set()
                    n+=1
            finally:enc.stdin.close()
            if enc.wait()!=0:raise RuntimeError(name+' encoder')
        print(name,n,flush=True)
    except BaseException:
        done.set()
        (root/'camera.failed').touch()
        raise
    finally:p.stop()
def main():
    with ThreadPoolExecutor(2) as pool:
        if sys.argv[2]=='scan':
            list(pool.map(scan,sensors))
            return
        assert sys.argv[2]=='record'
        fs=[pool.submit(record,name) for name in sensors]
        try:
            while not all(e.is_set() for e in ready.values()):
                for f in fs:
                    if f.done():f.result();raise RuntimeError('camera closed before ready')
                time.sleep(.05)
            atom(root/'camera.ready',str(os.getpid()))
            while not any(f.done() for f in fs):
                if (root/'camera.end').exists():break
                time.sleep(.05)
        finally:
            done.set()
            for f in fs:f.result()
if __name__=='__main__':
    try:main()
    except BaseException:
        if sys.argv[2]=='record':(root/'camera.failed').touch()
        raise
    finally:
        if sys.argv[2]=='record':(root/'camera.ready').unlink(missing_ok=True)
