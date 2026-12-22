"""Measure JPEG load and luminance at the deployment exposure using only V4L devices."""
from pathlib import Path
import json
import shlex
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]))
from remote_ops import run

code="""import cv2,json,sys,tempfile,time
from pathlib import Path
root=Path('/home/kong/so101/on_dpdkrf_20261119')
sys.path.insert(0,str(root/'scripts'))
from camera_profile import profile
devices=json.loads((root/'configs/so101.json').read_bytes())['cameras']
cap=[]; result={}
with tempfile.TemporaryDirectory() as scratch:
 state=Path(scratch)/'exposure.json'
 profile(state)
 try:
  for key,device in devices.items():
   camera=cv2.VideoCapture(device,cv2.CAP_V4L2);cap.append(camera)
   assert camera.isOpened()
   camera.set(cv2.CAP_PROP_FOURCC,cv2.VideoWriter_fourcc(*'MJPG'))
   camera.set(cv2.CAP_PROP_FRAME_WIDTH,640);camera.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
   for i in range(12):
    ok,frame=camera.read();assert ok
   assert frame.shape==(480,640,3)
   y=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY);ok,jpg=cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,90]);assert ok
   result[key]=dict(mean_luma=float(y.mean()),std_luma=float(y.std()),jpeg_bytes=len(jpg))
 finally:
  for camera in cap:camera.release()
  profile(state,restore=True)
print(json.dumps(dict(cameras=result,unix=time.time(),motor_or_serial_access=False,manual_exposure_ms=20,exposure_restored=True)))
"""
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--final-check',action='store_true');args=parser.parse_args()
    data=run('ue','taskset -c 0,1 /home/kong/miniconda3/envs/lerobot/bin/python -c '+shlex.quote(code),20)
    if data.get('exit')!=0:raise RuntimeError(data.get('stderr',data.get('error','unknown failure')))
    result=json.loads(data['stdout'])
    name='camera-light-final.json' if args.final_check else 'camera-light.json'
    (HERE/name).write_text(json.dumps(result,indent=2)+'\n')
    print(result)
