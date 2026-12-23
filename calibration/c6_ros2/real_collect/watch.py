"""Take one positioning scan per unique on-site request. No motion interface."""
from pathlib import Path
import sys,os,time,json,subprocess,shutil
from concurrent.futures import ThreadPoolExecutor
root=Path(os.environ['DATA'])
src=Path(__file__).resolve().parent
project=src.parents[2]
st=json.loads((root/'panel.json').read_text())
assert st['mode']=='waiting'
event=root/('start-'+st['nonce'])
def check():
    os.kill(int((root/'panel.pid').read_text()),0)
    assert not (root/'panel.closed').exists() and not (root/'stop.request').exists()
    assert json.loads((root/'panel.json').read_text())['nonce']==st['nonce']
while not event.exists():
    check()
    time.sleep(.15)
check()
dir=root/sys.argv[1]
dir.mkdir()
shutil.copy(event,dir/'operator_start')
(dir/'request.json').write_text(json.dumps(st,ensure_ascii=False,indent=2))
subprocess.run([sys.executable,str(src/'show.py'),'planning',dir.name,str(st['count']),'读取新摆位','手请保持在工作区外，定位、仿真通过后将启动。','2 倍速    ·    20 Hz    ·    回位后再摆放'],check=True)
def camera():
    with (dir/'scan.log').open('w') as f:
        subprocess.run(['bash',str(src/'camera.sh'),str(dir),'scan'],stdout=f,stderr=f,check=True)
def arm():
    data=subprocess.check_output([str(project/'calibration/c6_ros2/pico.sh'),'plan-snapshot'],cwd=project,text=True)
    (dir/'snapshot.log').write_text(data)
    path=Path(data.split('PICO_C6_OUTPUT ')[1].splitlines()[0])
    shutil.copy(path/'start.json',dir/'snapshot.json')
    print(data[-375:],flush=True)
with ThreadPoolExecutor(2) as pool:
    tasks=[pool.submit(f) for f in (arm,camera)]
    for t in tasks:t.result()
print(dir,flush=True)
