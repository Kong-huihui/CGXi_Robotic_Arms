"""Decode both model inputs end to end and check 20 Hz media timestamps."""
import sys,subprocess,time,json,hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import numpy as np
root=Path("out/gr00t/data")
def inspect(file):
    d=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height,nb_frames,time_base,codec_name,r_frame_rate:packet=pts,duration','-of','json',str(file)]))
    info=d['streams'][0]
    assert info['codec_name']=='h264' and info['width']==info['height']==256 and info['r_frame_rate']=='20/1'
    assert int(info['nb_frames'])==len(d['packets'])==1444
    step=int(info['time_base'].split('/')[1])//20
    assert all(row['pts']==i*step and row['duration']==step for i,row in enumerate(d['packets']))
    raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-xerror','-threads','1','-i',str(file),'-filter_threads','1','-vf','crop=256:144:0:56,scale=32:18','-pix_fmt','rgb24','-f','rawvideo','-'])
    a=np.frombuffer(raw,dtype=np.uint8).reshape(1444,18,32,3)
    assert np.ptp(a,axis=(1,2,3)).min()>30 and abs(np.diff(a[::20].astype('f'),axis=0)).mean((1,2,3)).max()>.25,file
    return dict(path=str(file),frames=len(a),sha256=hashlib.sha256(file.read_bytes()).hexdigest())
done={}
if Path('decoded.json').exists():done=json.load(open('decoded.json'))
with ThreadPoolExecutor(2) as pool:
    while len(done)<400:
        todo=[p for p in root.glob('*/videos/chunk-000/*/episode_*.mp4') if str(p) not in done]
        if not todo:
            time.sleep(3);continue
        for item in pool.map(inspect,todo):
            done[item['path']]=item
            if len(done)%10==0:
                print('RGB_VALID',len(done),time.ctime(),flush=True)
                Path('decoded.json').write_text(json.dumps(done))
assert sum(x['frames'] for x in done.values())==577600

