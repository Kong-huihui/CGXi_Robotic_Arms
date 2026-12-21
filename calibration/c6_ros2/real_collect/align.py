"""Bundle one accepted demo. Use the common clock, not equality of frame numbers."""
import sys, json, math, subprocess, os
from pathlib import Path
import numpy as np
from PIL import Image
def read(p):
    return json.loads(p.read_text())
def lines(p):
    return [json.loads(s) for s in p.read_text().splitlines()]
def gap(reg):
    return min(145.,max(.05,(-5.1+math.sqrt(5.1**2+.048*(reg-3.21)))/.024))
def nearest(t,obs):
    assert np.all(np.diff(t)>0) and t[0]<=obs[0] and obs[-1]<=t[-1]
    a=np.searchsorted(t,obs)
    return np.where(obs-t[a-1]<t[a]-obs,a-1,a)
def align(root):
    inc=read(root/'include.json')
    plan=read(root/'plan/01.json')
    assert inc['speed_factor']==plan['speed_factor']==2 and inc['placed_on_paper']
    records=lines(root/'move/trace.jsonl')
    fb={r['tick']:r for r in records if 'q_deg' in r}
    ack={r['tick']:r for r in records if 'ack' in r}
    assert len(fb)==max(fb)+1 and not any(r['gripper']['0x0201']==3 for r in fb.values())
    assert all(r['gripper']['0x0201']==2 for r in fb.values() if r['phase'] in ('lift','carry','lower'))
    count=plan['control_points'] if plan.get('online') else len(plan['points'])
    assert sum(r['ack']=='arm' for r in ack.values())==count
    end=next(i for i,r in fb.items() if r['frame']==plan['demo_points'])
    ticks=np.arange(0,end)
    tm=np.array([(r['arm_started']+r['arm_received'])/2 for r in fb.values()])
    # Preserve actual arm and bus setpoints on all ticks including waiting for feedback.
    act=[];state=[];phase=[];cmd=[];reg=995;q=fb[0]['q_deg']
    for i in ticks:
        r=fb[i]
        if i in ack:
            q,reg=ack[i]['q'],ack[i]['jaw_target']
        act.append([*q,gap(reg)])
        state.append([*r['q_deg'],gap(r['gripper']['0x0202'])])
        phase.append(r['phase'])
        cmd.append(ack[i]['ack'] if i in ack else 'wait')
    obs=tm[:end]
    assert np.all(np.diff(obs)>0)
    data=dict(state=np.array(state,dtype='f'),action=np.array(act,dtype='f'),phase=np.array(phase),
              obs_time=obs,cmd_kind=np.array(cmd),plan_index=np.array([fb[i]['frame'] for i in ticks]),
              gripper_state=np.array([fb[i]['gripper']['0x0201'] for i in ticks]))
    report=dict(episode=inc['episode'],folder=root.name,control_rows=end,active_s=tm[end]-tm[0],cycle_s=tm[-1]-tm[0],
                site=plan['site'],transport_gap_mm=float(np.median(data['state'][data['phase']=='carry',6])),cameras={})
    for k in ['beam','right_wrist']:
        cams=lines(root/'raw'/(k+'.jsonl'))
        assert all(r['index']==i and r['domain']=='timestamp_domain.global_time' for i,r in enumerate(cams))
        ctime=np.array([r['device_ms']*.001+(r['received']-r['wall']) for r in cams])
        seq=np.array([r['seq'] for r in cams])
        assert np.all(np.diff(seq)>0)
        idx=nearest(ctime,obs)
        data[k+'_index']=idx
        data[k+'_time']=ctime[idx]
        frames=int(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=nb_frames','-of','csv=p=0',str(root/'raw'/(k+'.mp4'))]))
        assert frames==len(cams)
        report['cameras'][k]=dict(frames=frames,gaps=int(seq[-1]-seq[0]+1-frames),
                    max_skew_ms=float(np.max(abs(ctime[idx]-obs))*1e3),median_skew_ms=float(np.median(abs(ctime[idx]-obs))*1e3))
    report['pair_p95_ms']=float(np.percentile(abs(data['beam_time']-data['right_wrist_time'])*1000,95))
    np.savez_compressed(root/'aligned.npz',**data)
    (root/'quality.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report))
if __name__=='__main__':align(Path(sys.argv[1]))
