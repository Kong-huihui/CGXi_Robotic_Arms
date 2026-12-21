"""Warm, read-only placement preview. No launch tokens or controller connection."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import numpy as np

from placement import Placement, Zone
from prepare import CHECK, COLLECT, ENV, ROOT, new_job, read, write


@contextmanager
def planner(job, reference):
    # Not a live scan. This snapshot is only a fixed pose for preview IK.
    (job/'replay').touch(exist_ok=False)
    for name in ('snapshot.json','right_wrist_lens.json'):
        shutil.copyfile(reference/name,job/name)
    with (job/'worker.log').open('x') as log, subprocess.Popen(
            ['bash','bridge.sh',job,'preview'],cwd=job,env=ENV,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True) as proc:
        def receive():
            for line in proc.stdout:
                if line.startswith('PREVIEW '):
                    return line[8:].strip()
                log.write(line)
            raise RuntimeError(f'preview worker exited, see {log.name}')

        def solve(site,lens):
            print(json.dumps(dict(site=site,lens=lens),allow_nan=False),file=proc.stdin,flush=True)
            return json.loads(receive())

        try:
            if receive()!='ready':
                raise RuntimeError('planner not ready')
            yield solve
        finally:
            proc.stdin.close()
            proc.wait(timeout=5)


def pair(camera, name, pipe, initialize):
    """Drain both streams concurrently. Use 16 fresh wrist depths per window."""
    align = camera.rs.align(camera.rs.stream.color) if name=='right_wrist' else None
    depths = []
    if initialize:
        for _ in range(21):
            pipe.wait_for_frames(2400)
    for _ in range(16):
        frames = pipe.wait_for_frames(2400)
        if align:
            d = align.process(frames).get_depth_frame()
            depths.append(np.array(d.get_data(),dtype='f')*(d.get_units()*1000))
    f = frames.get_color_frame()
    rgb = np.array(f.get_data())
    if rgb.shape!=(480,848,3):
        raise ValueError('camera dimensions')
    lens = f.profile.as_video_stream_profile().get_intrinsics()
    info = dict(sn=camera.sensors[name],fx=lens.fx,fy=lens.fy,
                cx=lens.ppx,cy=lens.ppy,coefficients=list(lens.coeffs))
    depth = None
    if depths:
        stack = np.stack(depths)
        stack[stack==0] = np.nan
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',RuntimeWarning)
            depth = np.nanmedian(stack,axis=0)
    return rgb, f.get_frame_number(), depth, info


def live(reference, panel, seconds):
    sys.path.insert(0,str(COLLECT))
    import camera
    zone = Zone.calibrate(reference)
    previous = read(panel/'panel.json')
    if panel.parent!=ROOT/'.isaacsim-local/real-data' or previous['mode']!='paused':
        raise RuntimeError('need the paused panel')
    pid = int((panel/'panel.pid').read_text())
    def stopped():
        if (panel/'stop.request').exists() or (panel/'panel.closed').exists():
            return True
        os.kill(pid,0)
        return int((panel/'panel.pid').read_text())!=pid

    if stopped():
        raise RuntimeError('panel stopped')
    job = new_job()
    camera.root = job
    meta = dict(beam_uv=zone.beam.tolist(), wrist_uv=zone.wrist.tolist(),
                tape_mm=zone.xyz.tolist(), reference=str(reference),
                preview_only=True, writes_enabled=False)
    write(job/'reference.json',meta)
    started = time.monotonic()
    state = Placement()
    count = windows = 0
    def show(label,message,detail='',mode='preview'):
        write(panel/'panel.json',dict(mode=mode,folder=str(job),count=previous['count'],preview_only=True,
              label=label,message=message,detail=detail,nonce=''))
    show('准备中','预热相机和规划器，批量采集暂停。')
    pipes = {}
    completed = False
    try:
        with (job/'events.jsonl').open('x',buffering=1) as events, ThreadPoolExecutor(2) as pool:
            def start(name):
                pipes[name] = camera.start(name,scan=True)
            futures = [pool.submit(start,name) for name in camera.sensors]
            with planner(job,reference) as solve:
                for future in futures:
                    future.result()
                last = None
                while time.monotonic()-started<seconds and not stopped():
                    t = time.monotonic()
                    pending = [pool.submit(pair,camera,name,pipes[name],not windows)
                               for name in ('beam','right_wrist')]
                    (b,i,_,_), (w,j,depth,lens) = [f.result() for f in pending]
                    if stopped():
                        break
                    windows += 1
                    camera.photo('beam',b[::2,::2])
                    camera.photo('right_wrist',w[::2,::2])
                    reason = ''
                    t1 = time.monotonic()
                    try:
                        site = zone.observe(b,w,depth,lens)
                    except ValueError as exc:
                        site,reason = None,str(exc)
                    new = state.update((i,j),site,lambda s:solve(s,lens))
                    now = time.monotonic()
                    if new and 'error' not in new:
                        count += 1
                    label,msg,info = '等待摆位','起点胶带附近未识别到奶龙。','白纸区不触发规划'
                    if reason:
                        label,msg,info = '观察中',reason,'已撤销先前预览'
                    if site:
                        label = '核对稳定性'
                        msg = ('仰姿头左' if site['head']=='left' else '仰姿头右')+f"   ·   前沿角 {site['edge_deg']:+.1f}°"
                        info = '等待下一组独立双视角画面'
                    if state.plan:
                        if 'error' in state.plan:
                            label,info = '规划未通过',state.plan['error']
                        else:
                            label = f'第 {count} 个摆位   ·   {state.plan["anchors"]} 个关键点通过'
                            info = '抓点 mm  '+str(np.round(state.plan['pick_mm'],1).tolist())+'   ·   仅预览'
                    row = dict(window=windows,seq=[i,j],elapsed_s=round(now-started,3),
                               window_ms=round((now-t)*1000,1),compute_ms=round((now-t1)*1000,1),
                               label=label,reason=reason,site=site,new_plan=new)
                    print(json.dumps(row,ensure_ascii=False,allow_nan=False),file=events)
                    if last!=label or new:
                        print(row,flush=True)
                        last = label
                    if stopped():
                        break
                    show(label,msg,info)
        completed = True
    finally:
        for pipe in pipes.values():
            pipe.stop()
        report = dict(windows=windows,plans=count,elapsed_s=round(time.monotonic()-started,3),
                      completed=completed,writes_enabled=False)
        write(job/'summary.json',report)
        print('END',report,flush=True)
        if read(panel/'panel.json')['folder']==str(job):
            show('连续预览结束' if completed else '预览中断',
                 f'共 {windows} 组画面，{count} 个摆位完成规划。未下发运动。',
                 '相机已关闭   ·   批量采集仍暂停   ·   最后一组预览',mode='paused')


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference',type=Path,help='empty pickup-zone scan at park')
    parser.add_argument('--panel',required=True,type=Path)
    parser.add_argument('--seconds',required=True,type=int)
    args=parser.parse_args()
    ref=args.reference.resolve(strict=True)
    if ref.parent!=CHECK or args.seconds<=0:
        parser.error('expected a local reference and a positive preview duration')
    live(ref,args.panel.resolve(strict=True),args.seconds)
