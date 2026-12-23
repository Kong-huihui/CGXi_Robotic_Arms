"""Prepare this dataset only after every new plan passed replay and both RGB streams were recorded."""
import csv,json,hashlib,math,sys,subprocess
from pathlib import Path
import numpy as np
from collections import Counter
here=Path(__file__).parent.resolve()
sys.path.insert(0,str(here))
import report_table_batch as report
V=(here/'out').resolve()
B=here.parent/'c6_nailong_20261217'
sim=V/'simulation'
vid=sim/'dual_rgb'
P=sim/'pick_200'
C=sim/'beam_camera_200'
read=lambda f:json.loads(f.read_text())
def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()
def ids(root,split):
    return read(root/'gr00t/data'/split/'meta/source_ids.json')
train,valid=ids(V,'train'),ids(V,'validation')
assert train==ids(B,'train')+list(range(101,201)) and valid==ids(B,'validation')
assert set(train).isdisjoint(valid) and len(set(train+valid))==200
assert all(sha(V/f.relative_to(B))==sha(f) for f in (B/'gr00t/data/validation').rglob('*') if f.is_file())
poses=read(C/'poses.json')['poses']
assert len(poses)==200 and poses[:100]==read(B/'simulation/beam_camera_100/poses.json')['poses']
assert all(abs(p['edge_deg'])<=15 and abs(p['dx_mm'])<=40 and 0<=p['inward_mm']<=160 for p in poses)
sites=lambda cases:np.array([[p['dx_mm'],p['inward_mm']] for p in cases])
pos=sites(poses)
assert len(set(map(tuple,pos)))==200
reserved=read(here.parent/'nailong_rank_1218/layout.json')['cases']
def closest(a,b):return float(np.linalg.norm(a[:,None,:]-b[None,:,:],axis=2).min())
min_test=closest(pos,sites(reserved));min_val=closest(pos[100:],pos[np.array(valid)-1])
assert min_test>7 and min_val>7
print('Disjoint',len(train),len(valid),len(reserved),min_test,min_val)
for split,n in [('train',190),('validation',10)]:
    ds=V/'gr00t/data'/split
    inf=read(ds/'meta/info.json')
    assert inf['total_episodes']==n and inf['total_frames']==n*1444 and inf['total_videos']==n*2
    assert len((ds/'meta/episodes.jsonl').read_text().splitlines())==n
    assert inf['fps']==20 and all(not inf['features']['observation.images.'+v]['info']['video.is_depth_map'] for v in ('beam','right_wrist'))
if 'layout' in sys.argv:sys.exit()
assert len(list((here/'baked').glob('*.npz')))==100
for i in range(1,201):
    key=f'{i:02}'
    pose=poses[i-1]
    ck=read(vid/'sync'/(key+'.json'))['check']
    plan=read(P/(key+'.json'))
    np.testing.assert_allclose([pose['x_mm'],pose['y_mm']],plan['start_mm'][:2],atol=.001)
    assert ck['passed'] and ck['unexpected'] is None and all(ck['checks'].values()) and ck['missed_steps']==0
    assert ck['id']==i and ck['plan_sha256']==sha(P/(key+'.json'))
    if i<=100:
        for f in (C/(key+'.usda'),P/(key+'.json')):
            assert sha(f)==sha(B/'simulation'/f.parent.name.replace('200','100')/f.name)
    else:
        assert ck==read(here/'baked'/(key+'.json'))
report.PREVIEW=sim
report.OUT=P
report.summarize([vid/'sync'])
subprocess.run([sys.executable,'-B','verify_all.py'],check=True)
for i in range(101,201):
    import pyarrow.parquet as pq
    j=train.index(i)
    tab=pq.read_table(V/f'gr00t/data/train/data/chunk-000/episode_{j:06d}.parquet')
    np.testing.assert_array_equal(tab['index'].to_numpy(),np.arange(1444)+j*1444)
    np.testing.assert_array_equal(tab['frame_index'].to_numpy(),np.arange(1444))
    np.testing.assert_array_equal(tab['episode_index'].to_numpy(),np.full(1444,j))
    src=np.load(here/'signals'/f'{i}.npz')
    np.testing.assert_array_equal(np.stack(tab['observation.state'].to_numpy()),src['state'])
    assert np.isfinite(src['state']).all()
    if i%25==0:print('Checked',i)
checks=read(P/'checks.json')
frames=sum(read(vid/'sync'/f'{i:02}.json')['frames'] for i in range(1,201))
new=poses[100:]
info=dict(total=200,train=train,validation=valid,additional_ids=list(range(101,201)),excluded_evaluation_xy=sites(reserved).tolist(),
    closest_evaluation_mm=min_test,closest_added_to_validation_mm=min_val,new_prone=sum(p['face']=='down' for p in new),
    new_head_left=sum(p['head']=='left' for p in new),new_tilt_ge12=sum(abs(p['edge_deg'])>=12 for p in new),new_inward_ge120=sum(p['inward_mm']>=120 for p in new),
    frames_per_replay_view=frames,frames_per_train_view=190*1444,windows_per_epoch=190*1429,
    max_error_mm=max(c['final_error_mm'] for c in checks),max_rotation_deg=max(c['final_rotation_deg'] for c in checks))
(V/'collection.json').write_text(json.dumps(info,indent=2)+'\n')
(P/'README.md').write_text("""# 奶龙 200 条右臂抓放轨迹

[轨迹回放](paths.html) · [汇总表](index.csv) · [逐项结果](checks.json) · [场景](../beam_camera_200/README.md)

01–100 号沿用原有示范，101–200 号在新位置独立求解。所有轨迹均通过 Isaac Sim PhysX 检查。每个 JSON 给出起始关节角与夹爪开度、抓点、释放点、20 Hz 同步指令、指尖中点和阶段。场景与轨迹用编号关联。逐项结果来自生成视频的同一次回放，包含对应方案的 SHA-256。

检查覆盖初始支承、非预期接触、双指夹持、试提、搬运、松开、落纸和弹性恢复。松开后目标中心偏差不超过 5 mm，姿态变化不超过 2°。这些指标反映规划示范质量，模型闭环能力需另外评估。
""")
(V/'README.md').write_text(f"""# C6 奶龙双视角抓放 · 200 条仿真示范

[数据清单](collection.json) · [轨迹检查](simulation/pick_200/README.md) · [双视角索引](simulation/dual_rgb/index.csv) · [位置分布](coverage.png)

在 2026 年 12 月 17 日的 100 条示范上增加 100 个独立起点。旧 90 条训练轨迹的顺序不变，新增轨迹接在后面，原有 10 条验证轨迹不变。全部 200 个位置的 XY 坐标互异，与闭环评测保留的 12 个位置最小距离为 {min_test:.2f} mm。后续若用原有评测集比较，需说明它的失败模式已用于指导补样。

新增 {info['new_prone']} 条俯卧、{info['new_head_left']} 条头朝左、{info['new_tilt_ge12']} 条绝对倾角至少 12°、{info['new_inward_ge120']} 条向内 120 mm 以上。各条件可以重叠。范围为横向 ±40 mm，向内 0–160 mm，倾角相对桌面前沿在 ±15° 内。

控制频率 20 Hz，物理频率 240 Hz，保存 60 Hz 仿真状态。双视角回放由 USD 几何和仿真状态通过 OpenGL 渲染。每路回放 424 × 240、30 fps，共 {frames:,} 帧。sync 文件记录物理步、相机变换、控制点时刻及视频哈希。模型只用横梁和腕部 RGB、关节角、夹爪开度及固定语言指令。没有真机数据和深度流。

训练视频取自同次回放，20 Hz，256 × 144 上下补边到 256 × 256。每条保留前 1,444 步，去掉退回后的静置与恢复。第 i 行在 i/20 秒观察，目标在 (i+1)/20 秒下发。动作按 16 步组成窗口，每轮折算为 271,510 个有效起点。训练 274,360 帧，验证 14,440 帧，均按每路计算。归一化只使用训练集。服务器运行 gr00t/verify.py 生成统计量，并用实际 GR00T 读取器复核每条轨迹。数据清单中的哈希仅覆盖上传内容。
""")
files=[f for f in V.rglob('*') if f.is_file() and f.name!='SHA256SUMS']
assert not any(f.is_symlink() for f in V.rglob('*'))
(V/'SHA256SUMS').write_text(''.join(f'{sha(f)}  ./{f.relative_to(V)}\n' for f in sorted(files)))
print('ALL_OK',len(files),len(checks),info['max_error_mm'],info['max_rotation_deg'],frames)

