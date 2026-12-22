"""Choose training starts before rollouts using only the split, pose and initial xy."""
import json, itertools, math
from pathlib import Path

ROOT=Path(__file__).resolve().parent
DEST=ROOT/'run/train_closed_loop'
def read(path):return json.loads(path.read_text())
def match():
    cfg=read(ROOT/'run/extension/summary.json')
    split=read(ROOT/'run/CGXi_right_plush_100/split_ids.json')
    assert split=={'train':cfg['train_ids'],'validation':cfg['validation_ids']}
    episodes={}
    for subset,ids in split.items():
        for i in ids:
            e=read(ROOT/f'data/episode_{i:03}/episode.json')
            assert e['id']==i and e['split']==subset and i not in episodes
            episodes[i]=(e['kind'],e['task'],*e['pose'][3:],e['x'],e['y'])
    def dist(i,j):return math.dist(episodes[i][-2:],episodes[j][-2:])*1000
    pairs=[]
    for pose in sorted(set(x[:-2] for x in episodes.values())):
        v=[i for i in split['validation'] if episodes[i][:-2]==pose]
        t=[i for i in split['train'] if episodes[i][:-2]==pose]
        assert len(v)==2 and len(t)==18
        selected=min(itertools.permutations(t,2),key=lambda a:sum(dist(i,j) for i,j in zip(v,a)))
        for i,j in zip(v,selected):
            pairs.append(dict(validation=i,train=j,kind=pose[0],distance_mm=round(dist(i,j),3)))
    return sorted(pairs,key=lambda row:row['validation'])

def selection(subset):
    if subset=='validation':return read(ROOT/'run/extension/summary.json')['validation_ids']
    assert subset=='train'
    pairs=read(DEST/'pairs.json')
    assert pairs==match()
    return [r['train'] for r in pairs]

if __name__=='__main__':
    pairs=match()
    DEST.mkdir(exist_ok=True)
    file=DEST/'pairs.json'
    if file.exists():assert pairs==read(file)
    else:file.write_text(json.dumps(pairs,indent=2)+'\n')
    print(pairs)
    ids=selection('train')
    print(ids[:5],ids[5:])

def comparison(payload):
    val=read(ROOT/'run/closed_loop/summary.json')
    offline=read(DEST/'matched_offline.json')
    by_train={row['id']:row for row in payload['rows']}
    by_val={row['id']:row for row in val['rows']}
    assert set(x['id'] for x in offline['train']['per_episode'])==set(by_train)
    assert set(x['id'] for x in offline['validation']['per_episode'])==set(by_val)
    p=payload['pairs']
    gap=[x['distance_mm'] for x in p]
    text=f'''<h2>用示范观测预测与自主执行的区别</h2>
<p>按相同姿态、朝向和语言提示配对，再选择起点平面距离总和最小的不同训练样本。两组起点相距 {min(gap):.1f}～{max(gap):.1f} 毫米。选样时没有使用模型的抓取结果。</p>
<div class="sheet"><table><thead><tr><th>场景</th><th>实际放稳</th><th>严格通过</th><th>关节角误差 (°)</th><th>开度误差 (mm)</th></tr></thead><tbody>'''
    for name,split,data in [('训练集抽样','train',payload),('留出验证集','validation',val)]:
        stats=data['stats']
        err=offline[split]
        assert err['n']==3010
        text+=f'''<tr><td>{name}</td><td>{stats["placed"]} / 10</td><td>{stats["strict"]} / 10</td><td>{err["joint_deg"]:.3f}</td><td>{err["gap_mm"]:.2f}</td></tr>'''
    text+='''</tbody></table></div><aside>放稳和严格通过来自 Isaac Sim 闭环测试。右侧两项在原示范图像和关节状态下离线计算，每隔 10 帧预测一次，取前 10 个动作与原示范对照，每组共 3,010 个动作。两种测量均使用第 12 轮权重和相同的 4 个噪声样本。离线只评估动作误差。</aside>
<details><summary>查看 10 对起点与对应回放</summary><div class="sheet"><table><thead><tr><th>姿态</th><th>起点间距 (mm)</th><th>训练集视频</th><th>验证集视频</th></tr></thead><tbody>'''
    for pair in p:
        a,b=by_train[pair['train']],by_val[pair['validation']]
        assert a['kind']==b['kind'] and a['task']==b['task']
        assert a['weights']==b['weights']==offline['weights']
        for k in ['noise','period','horizon','timeout','grip_percent','control_hz','physics_hz','render_hz']:
            assert a[k]==b[k]
        text+=f'''<tr><td>{a['pose_name']}</td><td>{pair["distance_mm"]:.1f}</td><td><a href="{a["video"]}">{a["id"]:03d} · {a["label"]}</a></td><td><a href="../closed_loop/{b["video"]}">{b["id"]:03d} · {b["label"]}</a></td></tr>'''
    text+='''</tbody></table></div></details><aside><a href="../closed_loop/report.html">留出集回放</a>　·　<a href="matched_offline.json">离线预测明细</a>　·　<a href="pairs.json">配对记录</a></aside>'''
    if (DEST/'closure_check.json').exists():
        check=read(DEST/'closure_check.json')
        assert len(check['rows'])==10
        text+='''<details><summary>闭爪时，模型与原示范相差多少</summary><p>取夹爪目标开度第一次小于 95 毫米的时刻，比较两个指垫的中点。示范位置由记录的实际关节角和开度做正运动学估算，模型位置取自物理仿真。正值表示模型更早闭爪或位置更高。95 毫米用于对齐动作阶段，不参与成功判定。</p><div class="sheet"><table><thead><tr><th>训练起点</th><th>提前时间 (s)</th><th>水平距离 (mm)</th><th>高度差 (mm)</th><th>实际放稳</th></tr></thead><tbody>'''
        for r in check['rows']:
            text+=f'''<tr><td>{r["id"]:03d}</td><td>{r["earlier_s"]:+.2f}</td><td>{r["xy_difference_mm"]:.1f}</td><td>{r["z_difference_mm"]:+.1f}</td><td>{"是" if by_train[r["id"]]["placed"] else "否"}</td></tr>'''
        text+='''</tbody></table></div></details>'''
    return text
