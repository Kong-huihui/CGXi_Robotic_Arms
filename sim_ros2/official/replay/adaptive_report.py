"""Run from CGxi after verify_delay.sh with /usr/bin/python3."""
import json,numpy as np,pathlib
def read(split):
 return {f.stem:{z['key']:z for z in [json.loads(l) for l in f.open()][1:]} for f in pathlib.Path('.isaacsim-local/official/adaptive',split).glob('*.jsonl')}

from scipy.signal import butter,sosfiltfilt
profiles=['base','gain','r']
def aggregate(clips):
 a=np.array([r[:12] for s in clips for r in s if r[11]],float)
 sos=butter(3,4,btype='highpass',fs=20,output='sos')
 energy=[]
 for s in clips:
  q=np.array([r[-1] for r in s])
  if len(q)>=32:
   high=sosfiltfilt(sos,np.diff(q,axis=0)*20,axis=0)[5:-5]
   energy.extend(np.sum(high**2,axis=1))
 return [len(a),a[:,1].mean(),np.percentile(a[:,1],95),a[:,2].mean(),a[:,4].sum(),np.sqrt(np.mean(energy)) if energy else None,a[:,5].min()]
def load(split):
 d=read('audit-'+split)
 assert set(d)==set(profiles)
 keys=[k for k in d['base'] if all('rows' in d[p][k] for p in profiles)]
 return d,keys

names={'reverse':'左右急反向 ±120 mm','lift':'0.4 秒上抬 180 mm 再放下','wrist':'连续转腕 ±65°','near':'J5 初始 1° · 前后 ±65 mm','noise':'6 Hz 微扰 ±1.5 mm','combined':'三轴平移与转腕','turnback':'横向转腕 ±40°','repeat':'连续 120 秒 · 20 个周期'}
output=[]
for split, label in [('test','第四轮验证'),('train','前三轮调参'),('stress','极端输入'),('long','重复运动')]:
 d,keys=load(split)
 assert len(keys)=={'train':27,'test':1,'stress':7,'long':1}[split]
 def summary(group):
  return [[None if x is None else round(float(x),5) for x in aggregate([d[p][k]['rows'] for k in group])] for p in profiles]
 items=[]
 for k in keys:
  z=d['base'][k]
  series=[]
  for i,r in enumerate(z['rows']):
   row=[r[7],d['r'][k]['rows'][i][12]]
   for p in profiles:
    point=d[p][k]['rows'][i]
    assert point[0]==r[0] and point[7]==r[7]
    row.extend([point[1],point[2],point[6],point[4]])
   series.append(np.round(row,4).tolist())
  items.append(dict(title=names.get(k,'第 '+k.replace('-',' 轮 · 起始帧 ')),points=series,stats=summary([k])))
 output.append(dict(title=label,stats=summary(keys),items=items))
path=pathlib.Path('sim_ros2/official/results/c6-adaptive.html')
path.write_text(pathlib.Path(__file__).with_name('adaptive.html.in').read_text().replace('INPUT_JSON',json.dumps(output,ensure_ascii=False,allow_nan=False)))
print(path)
