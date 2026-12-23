import json, csv, numpy as np
from pathlib import Path
from collections import Counter
data=json.loads(Path('compare.json').read_text())
ranking=data['models']
records=data['records']
best=ranking[0]
def seps(rows):
    return ''.join('| '+' | '.join(map(str,line))+' |\n' for line in rows)
def mm(n):
    return '—' if n is None else f'{n:.1f}'
summary = f"""# 奶龙抓放检查点对比
2026 年 12 月 18 日 · Isaac Sim 5.1 · GR00T N1.7-3B

共 {len(records)} 次闭环仿真。每个检查点使用相同的 12 个未见位置、同一场景顺序及种子 42 和 99。下表按落纸次数排序。

| 检查点 | 轮数 | 夹起 | 落纸 | 两次都落纸的位置 | 5 mm / 2° | 接触异常 | 无异常落纸 | 落纸平均偏差 mm | 全部偏差中位数 mm | 训练损失均值 |
|---|---|---|---|---|---|---|---|---|---|---|
"""
summary+=seps([[r['step'],r['epoch'],r['held'],r['placed'],str(r['both'])+'/12',r['precise'],r['flags'],r['clean_placed'],('—' if r['mean_success_mm'] is None else format(r['mean_success_mm'],'.2f')),mm(r['median_all_mm']),format(r['train_loss_last20'],'.5f')] for r in ranking])
summary+="""
训练损失取截至各检查点最近 20 条训练日志的均值。第 1.5 至 2.5 轮，均值从 0.02433 降至 0.01580，而落纸从 11/24 降至 0/24。选模型时以闭环抓放为主。

## 排名第一的检查点
"""
s=best['step']
sub=[r for r in records if r['step']==s]
types=Counter(r['first_flag'] for r in sub)
placed=[r for r in sub if r['placed']]
def pairs(step):
    return {(r['scene'],r['seed']) for r in records if r['step']==step and r['placed']}
opp=ranking[1]['step']
A,B=pairs(s),pairs(opp)
summary+=f"""
第 {s} 步完成 {best['placed']}/24 次落纸，其中原有 4 个位置为 {best['original4']}/8，新增 8 个位置为 {best['added8']}/16。该检查点 24 次试验的平均落点偏差为 {best['mean_all_mm']:.1f} mm，包含失败样本。共有 {best['clean_precise']} 次同时满足落纸、中心误差 ≤5 mm、相对起始姿态的三维旋转变化 ≤2°，且未触发非预期接触标记。

第 {s} 步和排名第二的第 {opp} 步逐次配对，{len(A & B)} 次都落纸，{len(A-B)} 次只有第 {s} 步落纸，{len(B-A)} 次只有第 {opp} 步落纸，{24-len(A|B)} 次都失败。两者的差距为 {(len(A)-len(B))*100/24:.1f} 个百分点。

按不同精度看，第 {s} 步有 {sum(r['error_mm']<=20 for r in placed)}/24 次落纸且中心误差不超过 20 mm，{sum(r['error_mm']<=10 for r in placed)}/24 次在 10 mm 内，{sum(r['error_mm']<=5 for r in placed)}/24 次在 5 mm 内。加入姿态变化不超过 2° 后，5 mm 内还剩 {best['precise']} 次。这些是同一批结果的不同判据。

12 个位置中，{best['both']} 个两次都成功，{best['placed']-2*best['both']} 个只成功一次，{12-best['placed']+best['both']} 个两次都失败。{24-best['placed']} 次失败中，{24-best['held']} 次没能稳抓，{best['held']-best['placed']} 次夹起后没能放到纸上。

{best['flags']} 次试验记录到非预期接触。按首次出现的部位分，指垫触及目标区外 {types['pad']} 次，连杆 {types['link']} 次，外壳 {types['housing']} 次，其他 {types['other']} 次。{best['placed']} 次落纸中有 {best['placed']-best['clean_placed']} 次带有该标记。标记不代表接触力的大小。

| 位置 | 横向 / 向内 mm | 摆放 | 种子 42 | 种子 99 | 最近已有位置 mm |
|---|---|---|---|---|---|
"""
def fmt(r):
    return ('落纸' if r['placed'] else ('夹起后未落纸' if r['held'] else '未稳抓'))+f" · {r['error_mm']:.1f} mm"
for c in data['cases']:
    rows=[r for r in sub if r['scene']==c['id']]
    pose=('仰卧' if c['face']=='up' else '俯卧')+('头朝左' if c['head']=='left' else '头朝右')+f" {c['edge_deg']:+}°"
    summary+=seps([[c['id'],f"{c['dx_mm']:+} / {c['inward_mm']}",pose,fmt(rows[0]),fmt(rows[1]),round(min(c['nearest_mm'].values()),2)]])
summary+="""
## 闭爪阶段复盘

第 16077 步在位置 12 的两次测试都出现双指接触，玩偶最高只抬升 1.5 和 7.6 mm。训练场景 96 同为俯卧、头朝左、+15°，相距 9.06 mm。把示范抓点平移到测试位置，在夹爪开度首次低于 90 mm 时，两次的指尖中点分别比示范计划高 17.4 和 12.2 mm，水平相差 14.9 和 9.1 mm。这个对照优先提示检查下探位置和闭爪时机。示范计划只用于事后分析，无法据此断定单一原因。

[位置 12 的指尖高度与开度曲线](approach.png)　·　[第 16077 步的闭爪比较](approach.csv)　·　[检查点总览](comparison.png)

闭爪比较以仰俯、头部方向相同的最近训练位置为参照。按玩偶的初始位置与角度对齐参考抓点，用 USD 中两个金属指尖端面的中心计算实际中点。前 25.1 秒内开度未收至 90 mm 的试验中，偏差留空。此处的 90 mm 是分析时选择的共同开度，未用于落纸计分。

## 口径和限制

- 动作下发频率 20 Hz，物理步进 240 Hz。每次查询执行 16 个动作，最后一段执行 4 个。共 1,444 个预测动作，随后补 120 个末指令。首个周期保持起始目标，其后按 240 Hz 插值跟随，最终目标保持约 6 秒再计分。仿真等待 H100 推理返回再步进，本次不测真机延迟。
- 模型接收横梁与腕部双视角 RGB、关节角、夹爪开度和固定指令。用训练时的 OpenGL 渲染器从 Isaac Sim 物理状态生成画面。没有把深度、玩偶位姿或参考动作传给模型。
- 夹起要求离桌、抬升至少 15 mm 并持续双指夹持至少 0.25 秒。落纸还要求末态在桌面、脱离指垫，玩偶中心位于 155 × 190 mm 白纸范围。精度项另外要求中心误差 ≤5 mm 且姿态变化 ≤2°。
- 异常接触指指垫触及指定弹性夹持区之外的部位，或手指其他部位、夹爪外壳、连杆等碰到玩偶。记录每次试验的首次异常接触，与抓放结果分开计数。这里没有执行真机动作。
- 12 个位置均未出现在训练或验证集中。01–04 与上一批位置相同，按本次 12 个环境一批的条件重跑。批大小影响噪声分配与接触模拟，不能把旧成绩合并。05–12 的绝对倾角为 14–15°。同一位置只重复两次，且同一组数据用于选取和比较检查点。结果适合在本组条件下选模型，无法估计全工作区或真机的成功率。
- 在浏览器中打开 [交互报告](report.html) 查看两个种子各自的轨迹。点选格子后可拖动时间轴。数据文件包括 [排名](ranking.csv)、[逐次测量](results.csv)、[位置](layout.json)。每个检查点的原始文件另行保留在本地项目的对应结果目录。
"""
if Path('match.mp4').exists() and Path('concat.txt').exists():
    pair=Path('concat.txt').read_text().splitlines()[0].split('_')[1:3]
    summary+=f"- [并排回放](match.mp4) 对比第 {pair[0]} 步和第 {pair[1]} 步。根据记录的物理状态重渲染横梁和右腕画面，以 4 倍速播放。先看种子 42，再看种子 99，每组依次展示位置 01–04、05–08、09–12。\n"
Path('summary.md').write_text(summary)
print('best',best)
print('scene scores',[(c['id'],sum(r['placed'] for r in sub if r['scene']==c['id'])) for c in data['cases']])
print('flags',Counter(r['first_flag'] for r in sub))
print('largest drift among placed',max(r['drift_mm'] for r in records if r['placed']))
print('clips',sum(r['travel_clips'] for r in records))

