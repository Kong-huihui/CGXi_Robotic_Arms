"""Re-evaluate complete traces with the pre-existing placement and strict scorers."""
from pathlib import Path
from unittest.mock import patch
import sys,json,subprocess,statistics
import numpy as np
import sim_results
from training_cases import selection
from design import EXP,CFG,PARENT,ROOT,STEPS,read,write
from audit import digest
RESULTS=EXP/'results'
LABEL={'parent':'续训前','control':'只用原示范','mixed':'加入纠偏'}
GROUP={'validation':'留出验证','train':'训练抽样','all':'合计'}
CLIPS=RESULTS/'clips'
CLIPS.mkdir(exist_ok=True)

def movie(paths,name):
    dest=CLIPS/(name+'.mp4')
    if dest.exists():return
    imgs=[np.load(f/'rgb.npy',mmap_mode='r') for f in paths]
    assert all(x.shape[1:]==(2,160,256,3) and x.dtype==np.uint8 for x in imgs)
    tmp=dest.with_suffix('.tmp.mp4')
    height=160*len(imgs)
    ff=['ffmpeg','-nostdin','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24',
        '-s',f'512x{height}','-r','20','-i','pipe:0','-an','-threads','2','-c:v','libx264',
        '-crf','16','-preset','veryfast','-pix_fmt','yuv420p','-movflags','+faststart',str(tmp)]
    with subprocess.Popen(ff,stdin=subprocess.PIPE) as proc:
        for t in range(max(map(len,imgs))):
            # Black if an interrupted trial has no further observation.
            proc.stdin.write(np.vstack([np.hstack(x[t]) if t<len(x) else np.zeros((160,512,3),'u1') for x in imgs]).tobytes())
        proc.stdin.close()
        assert proc.wait()==0
    tmp.replace(dest)

def pair(group,i,ids,meta):
    rows={}
    paths=[]
    name=f'episode_{i:03}'
    with np.load(ROOT/'data'/name/'signals.npz') as f:
        teacher=f['state'][:,:6]
        demo=int(np.flatnonzero(f['action'][:,6]<95)[0])
    for model in LABEL:
        folder=(PARENT if model=='parent' else EXP/model)/group/name
        if not (folder/'score.json').exists():return None
        paths.append(folder)
        cfg=meta[model]
        with patch.multiple(sim_results,CFG=dict(cfg,best_sha256=cfg['selected_sha256']),SPLIT=group,IDS=ids):
            m=sim_results.audit(folder)
        assert m['id']==i and m['period']==10 and m['horizon']==50
        if model!='parent':
            # Trial metadata is finalized after its simulator batch closes.
            if '--partial' in sys.argv and 'extra_updates' not in m:return None
            assert m['extra_updates']==STEPS and m['model']==model
        with np.load(folder/'rollout.npz') as z:
            n=len(z['state'])
            m['drift3']=float(np.mean(np.abs(z['state'][60,7:13]-teacher[60]))) if n>60 else None
            m['approach_deg']=[float(np.mean(np.abs(z['state'][t,7:13]-teacher[t]))) if n>t else None for t in (20,40,50,60,70,80)]
            ix=np.flatnonzero(z['target'][:,6]<95)
            m['demo_close_s']=demo/20
            m['policy_close_s']=int(ix[0])/20 if len(ix) else None
            m['early']=(demo-int(ix[0]))/20 if len(ix) else None
            m['roughness']=float(np.median(np.abs(np.diff(z['target'][:300,:6],n=2,axis=0)).max(-1))) if n>2 else None
        rows[model]=m
        if model!='parent':
            a=rows['parent']
            for k in ['kind','task','period','horizon','control_hz','physics_hz','render_hz','grip_percent','noise','timeout']:
                assert m[k]==a[k]
            assert np.linalg.norm(np.subtract(m['start_center'],a['start_center']))<.001
    movie(paths,name)
    return dict(group=group,id=i,pose=sim_results.ZH[rows['mixed']['kind']],file='clips/'+name+'.mp4',**rows)

def stats(rows,k):
    xs=[r[k] for r in rows]
    res={q:sum(bool(x[q]) for x in xs) for q in ['placed','success','lifted','blocked','one_or_more_steps','contact_table']}
    for q in ['drift3','early','roughness']:
        vals=[x[q] for x in xs if x[q] is not None]
        res[q]=round(statistics.median(vals),4) if vals else None
    res['n']=len(xs)
    res['approach_deg']=[]
    for j in range(6):
        available=[x['approach_deg'][j] for x in xs if x['approach_deg'][j] is not None]
        res['approach_deg'].append(round(statistics.median(available),3) if available else None)
    return res

def main():
    dataset=read(RESULTS/'manifest.json')
    if '--cases' in sys.argv:
        for m in dataset['rows']:
            movie([EXP/'cases'/f"episode_{m['id']:03}"],f"expert_{m['id']:03}")
        print('DONE',len(dataset['rows']));return
    meta={'parent':CFG}
    for model in ['control','mixed']:
        meta[model]=read(EXP/model/'summary.json')
        assert meta[model]['selected_sha256']==read(EXP/model/'verified.json')['sha256']
        assert meta[model]['manifest_sha256']==digest(RESULTS/'manifest.json')
    assert meta['control']['sampling_sha256']==meta['mixed']['sampling_sha256']
    rows=[]
    for group in ['validation','train']:
        ids=selection(group)
        for i in ids:
            row=pair(group,i,ids,meta)
            if row:
                rows.append(row)
                print('PAIR',group,i,[row[k]['label'] for k in LABEL])
    if '--partial' in sys.argv:return
    assert len(set(r['id'] for r in rows))==len(rows)==20
    assert len({r[k]['session'] for r in rows for k in LABEL})==60
    summary={}
    for g in GROUP:
        sel=[r for r in rows if g=='all' or r['group']==g]
        summary[g]={k:stats(sel,k) for k in LABEL}
        print('REPORT',g,summary[g])
    data=dict(rows=rows,summary=summary)
    write(RESULTS/'comparison.json',data)
    from page import build
    (RESULTS/'report.html').write_text(build(data,dataset))
if __name__=='__main__':main()
