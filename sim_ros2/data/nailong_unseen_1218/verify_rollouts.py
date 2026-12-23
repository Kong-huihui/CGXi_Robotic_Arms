from pathlib import Path
import json,numpy as np,csv,hashlib,sys,subprocess
layout=json.loads(Path('layout.json').read_text())
base=Path('../c6_nailong_20261217')
poses={int(r['id']):[float(r['x_mm']),float(r['y_mm'])] for r in csv.DictReader((base/'simulation/beam_camera_100/poses.csv').open())}
ids={k:json.loads((base/f'gr00t/data/{k}/meta/source_ids.json').read_text()) for k in ['train','validation']}
assert sorted(ids['train']+ids['validation'])==list(range(1,101))
val=np.load('val16077.npz')
for i,k in enumerate(ids['validation']):
    seq=json.loads((base/f'simulation/pick_100/{k:02}.json').read_text())['points'][:1444]
    truth=np.array([[*r['joints_deg'],r['gap_mm']] for r in seq],dtype='f')
    np.testing.assert_array_equal(val['truth'][i],truth)
np.testing.assert_array_equal(val['ids'],ids['validation'])
print('Validation targets match all ten source episodes')
for name in sys.argv[1:]:
 p=Path(name)
 d=dict(np.load(p/'results.npz'))
 assert d['pred'].shape==(91,4,16,7)
 assert d['pose'].shape==(1564*3,4,7)
 assert d['log'].shape[:2]==(1564,4)
 assert all(np.isfinite(v).all() for k,v in d.items() if k!='links')
 u=d['pred'].transpose(1,0,2,3).reshape(4,-1,7)[:,:1444].copy()
 u[:,:,6]=np.clip(u[:,:,6],.05,145)/1000
 np.testing.assert_allclose(u,d['points'][:,1:1445],rtol=0,atol=1e-9)
 for c,r in zip(layout['cases'],json.loads((p/'summary.json').read_text())):
    j=c['id']-1
    xy=d['pose'][0,j,:2]*1000
    np.testing.assert_allclose(xy,[c['x_mm'],c['y_mm']],atol=.2)
    nearest=min(np.linalg.norm(xy-v) for v in poses.values())
    assert nearest>9
    final=d['pose'][-1,j,:2]*1000
    np.testing.assert_allclose(final,[r['final_x_mm'],r['final_y_mm']],atol=.05)
    stable=float(np.linalg.norm(d['pose'][-300:,j,:3]*1000-d['pose'][-1,j,:3]*1000,axis=1).max())
    print(name,c['id'],'nearest',round(nearest,2),'final5s_range_mm',round(stable,3),'contact',r['unexpected'])
    if r['center_on_paper_and_released']:
        assert np.all(np.abs(final-layout['goal_mm'])<[77.5,95])
        assert r['held'] and r['final_table'] and not r['final_both']
 vid=p/'closed_loop_4x.mp4'
 if vid.is_file():
    subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-xerror','-threads','3','-i',str(vid),'-f','null','-'],check=True)
    print('video decoded',vid)

