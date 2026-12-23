"""Create paired simulation reports and check the coverage of each evaluation."""
from pathlib import Path
import csv
import json
import re
import subprocess
import numpy as np

root=Path(__file__).resolve().parent
original=root.parent/'nailong_rank_1218'
template=(original/'template.html').read_text()
template=re.sub(r'<section><div class="row"><h2>失败案例复盘</h2>.*?</section>', '', template)
template=re.sub(r"el\('inspect'\).onclick=.*", '', template)
template=template.replace('01–04 为上轮位置，05–12 为新增位置。','01–04 的倾角绝对值为 0–9°，05–12 为 14–15°。')
template=template.replace('原 4 个位置同批重新测试，未混入先前 4 个一批的结果。','轮数从扩充训练集时起算，第 16077 步是扩充前的基线。训练损失取检查点前含当步的 20 条训练日志均值。')
template=template.replace('<li>90 条训练轨迹','<li>190 条训练轨迹').replace('新增 8 个位置','其中 8 个位置').replace('折算轮数','新增轮数')
template=template.replace('奶龙抓放 · 检查点闭环对比','奶龙抓放 · __GROUP__').replace('同一组未见位置上的表现','相同位置与随机种子的闭环比较')
template=template.replace('<p id="subtitle"', '<p>__NOTE__</p><p id="subtitle"')
template=template.replace('落纸率首位','落纸排名首位')
assert '__APPROACH__' not in template
names={'repeat':'原有 12 个位置','fresh':'新选 12 个位置'}
notes={'repeat':'原位置未加入训练。扩充示范时参考了这组的失败情况，适合复查改进效果。',
       'fresh':'新位置在检查点评测前固定，距 200 条示范和原评测位置至少 7.02 mm。仰俯、头部朝向和倾角与原组一一对应。'}
summary=['# 奶龙抓放 · 扩充训练集后的闭环验证','',
         '训练 190 条，验证 10 条。仅在 Isaac Sim 中评测，每个位置用种子 42 和 99 各试一次。两组分别计分。第 16077 步为基线。','']
comparisons=[]
for name,label in names.items():
    d=root/name
    if not (d/'compare.json').exists(): continue
    data=(d/'compare.json').read_text()
    obj=json.loads(data)
    models=sorted(obj['models'],key=lambda r:r['step'])
    trials=obj['records']
    if len(models)<2:continue
    assert models[0]['step']==16077
    html=template.replace('__GROUP__',label).replace('__NOTE__',notes[name]).replace('__PAYLOAD__',data)
    (d/'report.html').write_text(html)
    subprocess.run(['node',str(original/'test_report.cjs')],cwd=d,check=True)
    summary.extend([f"## [{label}]({name}/report.html)",'',notes[name],'',
             '| 新增轮数 | 步数 | 夹起 | 落纸 | 落纸率 | 两次落纸的位置 | 5 mm 且 2° 内 | 非预期接触 | 无异常落纸 | 落纸均差 mm |',
             '|---|---|---|---|---|---|---|---|---|---|'])
    for m in models:
        err='—' if m['mean_success_mm'] is None else f"{m['mean_success_mm']:.2f}"
        summary.append(f"| {m['epoch']:g} | {m['step']} | {m['held']} | {m['placed']} | {m['placed']/24:.1%} | {m['both']}/12 | {m['precise']} | {m['flags']} | {m['clean_placed']} | {err} |")
    summary.append('')
    def chosen(step):
        rows={(r['scene'],r['seed']):r for r in trials if r['step']==step}
        assert len(rows)==24
        return rows
    old=chosen(16077)
    last=models[-1]['step']
    new=chosen(last)
    assert old.keys()==new.keys()
    paired={(a,b):sum((old[k]['placed'],new[k]['placed'])==(a,b) for k in old) for a in (False,True) for b in (False,True)}
    summary.append(f"第 {last} 步与基线配对。两者都落纸 {paired[1,1]} 次，新增成功 {paired[0,1]} 次，原成功变失败 {paired[1,0]} 次，都失败 {paired[0,0]} 次。")
    for k in sorted(old):
        a,b=old[k],new[k]
        comparisons.append(dict(group=name,scene=k[0],seed=k[1],dx_mm=a['dx_mm'],inward_mm=a['inward_mm'],face=a['face'],head=a['head'],edge_deg=a['edge_deg'],
                                step=last,baseline_placed=a['placed'],new_placed=b['placed'],baseline_held=a['held'],new_held=b['held'],baseline_error_mm=a['error_mm'],
                                new_error_mm=b['error_mm'],baseline_rotation_deg=a['rotation_deg'],new_rotation_deg=b['rotation_deg'],baseline_flag=a['first_flag'],new_flag=b['first_flag']))
    summary.extend(['',f'[逐次明细]({name}/results.csv)　[汇总数据]({name}/ranking.csv)'+''.join(f"　[第 {s} 步与基线回放]({name}/match_{s}.mp4)" for s in (33047,50016) if (d/f"match_{s}.mp4").exists()),''])
if comparisons:
    with (root/'pairs.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=comparisons[0])
        writer.writeheader()
        writer.writerows(comparisons)
if (root/'loss_check.csv').exists():
    summary.extend(['## 训练损失与留出示范上的误差','',
        '训练损失取截至检查点最近 100 条日志的均值。第 16077 步来自旧训练集，之后各行来自扩充版，归一化统计随训练集改变。','',
        '开环误差以相同的 10 条留出示范为参照，每 16 步重新读入示范状态与双路 RGB。对 14,440 个动作计算平均绝对误差，闭爪段指第 7 秒至第 24 秒。开度偏差为预测值减示范值，正值表示指令偏宽。','',
        '| 步数 | 训练 loss | 全程关节角误差 ° | 全程开度误差 mm | 闭爪段开度误差 mm | 闭爪段开度偏差 mm |',
        '|---|---|---|---|---|---|'])
    for row in csv.DictReader((root/'loss_check.csv').open()):
        summary.append(f"| {row['step']} | {float(row['train_mean100']):.6f} | {float(row['arm_mae_deg']):.4f} | {float(row['jaw_mae_mm']):.3f} | {float(row['close_jaw_mae_mm']):.3f} | {float(row['close_jaw_bias_mm']):+.3f} |")
    summary.extend(['','[开环误差和训练损失](loss_check.csv)　[闭环前 30 秒开度和接触记录](grasp.csv)　[逐次配对](pairs.csv)'])
summary.extend(['','## 判据','',
    '- 双指夹持、离桌且抬升至少 15 mm，持续 0.25 秒计为夹起。夹起后释放，玩偶接触桌面且中心在白纸内计为落纸。严格精度另要求中心偏差 ≤5 mm、姿态变化 ≤2°。',
    '- 非预期接触单列。每场至多计一次，包含指垫触及其他区域、夹爪连杆或外壳碰到玩偶。落纸均差只统计成功场次。',
    '- 双路 RGB、关节角、开度及固定语言指令作为输入。20 Hz 控制、240 Hz 物理步进、60 Hz 状态回放。没有深度、玩偶位姿或真机数据输入。',
    '- 每组为 12 个位置的重复试验，样本有限。仅反映该区域和这些姿态的仿真表现。','',
    '[训练损失和学习率](../c6_nailong_20261218_4ep/loss.png)　[训练日志数据](../c6_nailong_20261218_4ep/metrics.csv)'])
if comparisons:
    (root/'summary.md').write_text('\n'.join(summary)+'\n')
    print('\n'.join(summary[:14]))
