"""Compare the three policies with the project scorer. No cherry-picking."""
import sys,subprocess,statistics
from unittest.mock import patch
from pathlib import Path
import numpy as np
import sim_results
from training_cases import selection
from design import EXP,PARENT,CFG,ROOT,read,write,STEPS,case
from audit import digest
import fresh,geometry
RESULTS=EXP/'results'
CLIPS=RESULTS/'clips'
CLIPS.mkdir(exist_ok=True)
MODELS=['parent','control','mixed']
GROUPS={'fresh':fresh.IDS,'validation':selection('validation'),'train':selection('train')}

def folder(model,group,i):
    base=PARENT if model=='parent' and group!='fresh' else EXP/model
    return base/group/f'episode_{i:03}'

def trial(model,group,i,cfg):
    p=folder(model,group,i)
    ids=GROUPS[group]
    with patch.multiple(sim_results,CFG=dict(cfg,best_sha256=cfg['selected_sha256'],fresh_ids=fresh.IDS),SPLIT=group,IDS=ids):
        m=sim_results.audit(p)
    assert m['id']==i and m['control_hz']==20 and m['physics_hz']==240 and m['render_hz']==60
    assert m['period']==10 and m['horizon']==50 and m['grip_percent']==20
    if model!='parent':assert m['model']==model and m['extra_updates']==STEPS
    if group=='fresh':
        c=read(fresh.FOLDER/f'data/episode_{i:03}/episode.json')
        assert m['task']==c['task'] and m['kind']=='standing'
        assert np.linalg.norm(np.array(m['start_center'][:2])-[c['x'],c['y']])<.001
    m['diagnosis']=geometry.diagnose(p,m['kind']=='standing')
    return m

def summary(rows,k):
    trials=[r[k] for r in rows]
    d={item:sum(bool(m[item]) for m in trials) for item in ['placed','success','lifted','blocked','contact_table','both_steps']}
    d['n']=len(rows)
    z=[m['diagnosis']['z_mm'] for m in trials if m['diagnosis']['closed_at'] is not None]
    d['closed45']=len(z)
    d['forecast_only']=sum(m['diagnosis'].get('forecast_only',False) for m in trials)
    d['median_abs_z']=round(statistics.median(map(abs,z)),2) if z else None
    return d

def main():
    partial='--partial' in sys.argv
    manifest=read(RESULTS/'manifest.json')
    if '--cases' in sys.argv:
        for m in manifest['rows']:
            i=m['id']
            movie([EXP/'cases'/f'episode_{i:03}'],f'expert_{i:03}')
        print('DONE',len(manifest['rows']))
        return
    meta={'parent':CFG}
    for model in MODELS[1:]:
        meta[model]=read(EXP/model/'summary.json')
        assert meta[model]['selected_sha256']==read(EXP/model/'verified.json')['sha256']
        assert meta[model]['manifest_sha256']==digest(RESULTS/'manifest.json')
    assert meta['mixed']['sampling_sha256']==meta['control']['sampling_sha256']
    rows=[]
    for group,ids in GROUPS.items():
        for i in ids:
            ps=[folder(k,group,i) for k in MODELS]
            if partial and not all((p/'score.json').exists() and 'extra_updates' in read(p/'score.json') for p in ps):continue
            r={k:trial(k,group,i,meta[k]) for k in MODELS}
            for k in MODELS[1:]:
                for key in ('kind','task','period','horizon','control_hz','physics_hz','render_hz','grip_percent','noise','timeout'):
                    assert r[k][key]==r['parent'][key]
                assert np.linalg.norm(np.subtract(r[k]['start_center'],r['parent']['start_center']))<.001
            rows.append(dict(id=i,group=group,kind=r['parent']['kind'],**r))
            print('PAIR',i,[r[k]['label'] for k in MODELS])
            movie(ps,f'episode_{i:03}')
    if partial:return
    assert len(rows)==len({r['id'] for r in rows})==28
    assert len({r[k]['session'] for r in rows for k in MODELS})==84
    old=[r for r in rows if r['group']!='fresh']
    sets={'fresh':[r for r in rows if r['group']=='fresh'],
          'oldstanding':[r for r in old if r['kind']=='standing'],
          'standing':[r for r in rows if r['kind']=='standing'],
          'lying':[r for r in old if r['kind']!='standing'],
          'validation':[r for r in old if r['group']=='validation'],
          'train':[r for r in old if r['group']=='train'],'matched':old}
    stats={g:{k:summary(sub,k) for k in MODELS} for g,sub in sets.items()}
    for g,v in stats.items():print('REPORT',g,[(v[k]['placed'],v[k]['success'],v[k]['n']) for k in MODELS])
    data=dict(summary=stats,rows=rows)
    write(RESULTS/'comparison.json',data)
    from page import render
    (RESULTS/'report.html').write_text(render(data,manifest))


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


if __name__=='__main__':main()
