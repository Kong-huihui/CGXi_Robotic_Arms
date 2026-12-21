"""Supervised timing test or local RGB collection. One fresh scan, plan and start per round."""
import os
import sys
import time
import tempfile
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from prepare import CHECK, COLLECT, ENV, ROOT, prepare, read, scan, write
from isaac_paths import NoCandidate


def active(panel):
    os.kill(int((panel/'panel.pid').read_text()),0)
    if (panel/'panel.closed').exists() or (panel/'stop.request').exists():
        raise InterruptedError('panel stopped')


def changed_placement(job, error):
    """Only discard a stale scene during the read-only check before launch."""
    if not str(error).startswith('check failed (') or (job/'token').exists() or (job/'move').exists():
        return False
    lines=(job/'check.log').read_text().splitlines()
    return any('g6_clearance.ClearanceError: '+reason in lines for reason in
               ('toy visual matches disagree','toy visual match lost','wrist target lost'))


def capture(job, panel, reference):
    """Keep both streams open while waiting for two stable views of a new placement."""
    import numpy as np
    from continuous import pair
    from placement import Placement, Zone, agrees
    sys.path.insert(0,str(COLLECT))
    import camera
    camera.root=job
    zone=Zone.calibrate(reference)
    rejected=read(job/'rejected.json') if (job/'rejected.json').exists() else None
    initial=read(panel/'panel.json')['message']
    tracker=Placement()
    pipes={}
    def open_stream(k):
        pipes[k]=camera.start(k,scan=True)
    try:
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(open_stream,camera.sensors))
            while True:
                active(panel)
                reads=[pool.submit(pair,camera,k,pipes[k],tracker.last_seq is None)
                       for k in ('beam','right_wrist')]
                (a,i,_,la),(b,j,depth,lb)=[f.result() for f in reads]
                camera.photo('beam',a[::2,::2])
                camera.photo('right_wrist',b[::2,::2])
                try:
                    site=zone.observe(a,b,depth,lb)
                    hint=initial
                except ValueError as exc:
                    print(exc,flush=True)
                    hint=str(exc)
                    site=None
                state=read(panel/'panel.json')
                if state['folder']==str(job) and state['mode']=='paused' and state['message']!=hint:
                    write(panel/'panel.json',dict(state,message=hint))
                if tracker.update((i,j),site,lambda s:s) and not agrees(site,rejected):
                    for k,img,lens in [('beam',a,la),('right_wrist',b,lb)]:
                        camera.photo(k+'_site',img)
                        write(job/(k+'_lens.json'),lens)
                    np.save(job/'depth_mm.npy',depth)
                    print('STABLE',site,flush=True)
                    return
    finally:
        for pipe in pipes.values():
            pipe.stop()


def series(panel, reference, dataset=None):
    first,last=1,3
    if dataset:
        from bundle import next_episode, save
        if dataset.parent!=ROOT/'.isaacsim-local/real-data':
            raise ValueError('expected a project dataset')
        first,last=next_episode(dataset),30
        if first>last:return
    run=Path(tempfile.mkdtemp(dir=CHECK,prefix='series.'))
    print('SERIES',run,flush=True)
    rows=[]
    rejected=None
    work=ROOT/'.isaacsim-local/camera-check'
    env=dict(ENV,HOME=str(work/'home'),TMPDIR=str(work/'tmp'),XDG_CACHE_HOME=str(work/'cache'),
             XDG_CONFIG_HOME=str(work/'home/.config'),PYTHONPATH=str(work/'sdk'))
    def show(job,label,msg,detail=None):
        st=read(panel/'panel.json')
        if st['mode']!='paused':
            raise RuntimeError('panel busy')
        if dataset:st['count']=n-1
        if detail is None:detail='本机双路 RGB  ·  2 倍速  ·  20 Hz' if dataset else '本轮现场确认后点绿色按钮启动  ·  2 倍速  ·  不录制'
        write(panel/'panel.json',dict(st,folder=str(job),label=label,message=msg,nonce='',detail=detail))
    def acquire(job,times):
        if rejected:
            write(job/'rejected.json',rejected)
            show(job,f'第 {n}/{last} 轮 · 请换摆位','本次没有通过仿真的路线，右臂未启动。')
        else:
            show(job,f'第 {n}/{last} 轮 · 正在取景','右臂已停稳。请摆好奶龙，手撤出后保持摆位。')
        t=time.monotonic()
        with (job/'scan.log').open('x') as log:
            subprocess.run(['/home/workcell/miniconda3/envs/myenv/bin/python','-Bu',Path(__file__).resolve(),
                            'capture',job,panel,reference],env=env,check=True,stdout=log,stderr=subprocess.STDOUT)
        times['scan']=round(time.monotonic()-t,3)
        show(job,f'第 {n}/{last} 轮 · '+('Isaac Sim 抓放验证' if dataset else '正在准备'),
             '摆位已锁定，请保持位置，等待本轮绿色按钮。')
    n=first
    while n<=last:
        active(panel)
        job,scene=scan(acquire)
        if scene['notes'] or scene['face']!='up' or scene['beam_head']!=scene['wrist_head']:
            raise ValueError(scene)
        active(panel)
        profile='up-right-low' if scene['beam_head']=='right' else 'up-left'
        try:
            prepare(SimpleNamespace(command='trial',folder=job,profile=profile,episode=n if dataset else None,
                  edge_deg=scene['edge_deg'],isaac=bool(dataset),online=True,panel=panel,regrip_once=True,regression=False))
        except NoCandidate:
            rejected=read(job/'target.json')
            print('REPOSITION',job,flush=True)
            continue
        except RuntimeError as exc:
            if not changed_placement(job,exc):
                raise
            active(panel)
            rejected=None
            show(job,'摆位已变化 · 重新取景','机械臂未启动，保持新摆位即可。')
            print('RESCAN',job,flush=True)
            continue
        rejected=None
        if (job/'regrip_summary.json').exists():
            print('HOLD REVIEW',job,flush=True)
            return
        result=read(job/'move/result.json')
        _,status,row,_=read(job/'status/state.json')
        if (status['queue'] or row['moving']
                or row['path_status'] or row['mode']!=103 or row['gripper']['0x0201']!=1 or row['gripper']['0x0202']!=995):
            raise RuntimeError('return incomplete')
        if result.get('missed') and not result['held_seen']:
            show(job,'空夹 · 已回起点','本次未计入，请调整奶龙摆位。')
            print('MISSED',job,flush=True)
            continue
        if result['acked']!=1028 or not result['held_seen']:
            raise RuntimeError('incomplete transfer')
        if dataset and result.get('recovered'):
            show(job,'补夹后已放好，空爪已回位','本次仅保留诊断记录，请换摆位。')
            print('RECOVERED',job,flush=True)
            continue
        tm=read(job/'timing.json')
        ev=read(job/'move/times.json')
        item=dict(round=n,job=str(job),ready=tm['ready_wall'],click=ev['click'],motion=ev['joint_motion'],
                  end=ev['phase_done'],verified=(job/'status/state.json').stat().st_mtime,
                  rebound_mm=result['max_rebound_mm'],wait_ticks=result['release_wait_ticks'])
        if rows:
            prev=rows[-1]
            item.update(end_to_ready=item['ready']-prev['end'], verified_to_ready=item['ready']-prev['verified'],
                        end_to_motion=item['motion']-prev['end'])
        rows.append(item)
        write(run/'rounds.json',rows)
        if dataset:
            show(job,f'第 {n}/30 条 · 核对双路视频','已停稳，可以换摆位。')
            save(job,dataset,n)
        print('FINISHED',item,flush=True)
        n+=1
    if dataset:
        show(job,'30 条完成 · 空爪回起点停稳','双路 RGB 和动作数据已在本机保存。','采集结束')
    else:
        show(job,'三轮完成 · 空爪回起点停稳','已独立核实静止、队列空，采集暂停。','试抓结束  ·  不录制')


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1]=='capture':
        capture(*(Path(x).resolve(strict=True) for x in sys.argv[2:]))
    elif sys.argv[1]=='trial' and len(sys.argv)==4:
        series(*(Path(x).resolve(strict=True) for x in sys.argv[2:]))
    elif sys.argv[1]=='collect' and len(sys.argv)==5:
        series(*(Path(x).resolve(strict=True) for x in sys.argv[2:]))
    else:
        raise SystemExit('series.py trial PANEL EMPTY_PARK_SCAN')
