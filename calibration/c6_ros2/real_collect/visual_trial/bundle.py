"""Export measured RGB / state / action after a completed supervised online episode."""
import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image
from prepare import COLLECT, PYTHON, read, write
from tracker import silhouette


def next_episode(root):
    n=1
    while (root/f'run{n:02}').is_dir():
        episode=root/f'run{n:02}'
        if (read(episode/'include.json')['episode']!=n or not (episode/'aligned.npz').is_file()
                or read(episode/'quality.json')['episode']!=n):
            raise ValueError(f'incomplete {episode}')
        n+=1
    return n


def placement(job):
    # Near the end of recovery the empty gripper is clear of the paper.
    with (job/'move/trace.jsonl').open() as trace:
        tick=next(r for r in map(json.loads,trace) if r.get('phase')=='rest')
    t=tick['arm_received']
    frames=[json.loads(s) for s in (job/'raw/beam.jsonl').read_text().splitlines()]
    index=min(frames,key=lambda f:abs(f['received']-t))['index']
    path=job/'placed.png'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-ss',str(index/30),'-i',
                    job/'raw/beam.mp4','-frames:v','1',path],check=True)
    image=np.array(Image.open(path).convert('RGB'))
    y,x=np.nonzero(silhouette(image))
    # Centre of the orange silhouette inside the four taped paper corners.
    u,v=float(x.mean()),float(y.mean())
    if not (90<u<138 and 76<v<106):
        raise ValueError(f'check paper placement {u,v} in {path}')
    return [u,v]


def save(job,root,n):
    st=read(job/'move/result.json')
    plan=read(job/'plan/direct.json')
    req=read(job/'request.json')
    if (req['episode']!=n or not plan['online'] or st['mode']!='move'
            or st['acked']!=1028 or not st['held_seen'] or (job/'camera.failed').exists()):
        raise ValueError('incomplete live transfer')
    center=placement(job)
    out=root/f'run{n:02}'
    staging=root/('.'+out.name+'-'+job.name)
    staging.mkdir()
    for k in ('move','plan','status'):
        (staging/k).mkdir()
    for k in ('move/result.json','move/trace.jsonl','move/times.json','status/state.json',
              'request.json','scene.json','plan/direct.json','placed.png','timing.json',
              'beam_site.png','right_wrist_site.png','beam_lens.json','right_wrist_lens.json'):
        shutil.copyfile(job/k,staging/k)
    shutil.copytree(job/'raw',staging/'raw')
    if req.get('isaac'):
        idx=plan['isaac_id']
        selection=read(job/'plan/selection.json')
        if selection['chosen']!=idx or not read(job/f'sim/{idx:02}.json')['passed']:
            raise ValueError('missing successful Isaac result')
        (staging/'sim').mkdir()
        for k in ('plan/selection.json',f'plan/{idx:02}.usda',f'sim/{idx:02}.json'):
            shutil.copyfile(job/k,staging/k)
        shutil.copyfile(job/f'plan/{idx:02}.json',staging/'sim/nominal.json')
    site=plan['site'].copy()
    theta=np.radians(site['edge_deg'])
    delta=site['offset_mm']*(1 if site['head']=='right' else -1)
    x,y=plan['pick_mm'][:2]-delta*np.array([np.cos(theta),np.sin(theta)])
    site.update(x_mm=float(x),y_mm=float(y))
    write(staging/'site.json',site)
    write(staging/'plan/01.json',dict(plan,site=site,speed_factor=2,demo_points=760,
                                    control_points=st['acked'],trajectory='move/trace.jsonl'))
    write(staging/'include.json',dict(episode=n,placed_on_paper=True,speed_factor=2,
                                      beam_center_uv=center,source=str(job)))
    subprocess.run([PYTHON,'-B',COLLECT/'align.py',staging],check=True)
    q=read(staging/'quality.json')
    q['folder']=out.name
    if req.get('isaac'):
        q.update(planner=plan['source'],variation=plan['variation'],isaac_id=idx)
    q['review_video_gaps']=any(c['gaps'] for c in q['cameras'].values())
    write(staging/'quality.json',q)
    if out.exists():
        raise FileExistsError(out)
    staging.rename(out)
    print('SAVED',out,flush=True)
