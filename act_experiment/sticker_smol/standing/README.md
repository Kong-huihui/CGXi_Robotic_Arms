# SmolVLA 站立抓取纠偏对照

任务是右臂把玩偶放到半径 50 mm 的蓝色贴纸上，终态不限。站立指玩偶的初始姿态。查看[交互报告](../run/standing/results/report.html)、[逐条评分](../run/standing/results/comparison.json)和[示范清单](../run/standing/results/manifest.json)。

## 控制链路

本实验只运行 Isaac Sim。[启动器](run.sh)使用独立网络命名空间，项目之外只读。仿真进程用[本地管道](../no_gap/simrun.py)与 [SmolVLA 推理进程](serve.py)交换数据。输入为顶视图、右腕图、右臂六关节实测角和姿态提示。模型看不到物体真值、坐标、夹爪开度或接触记录。

[闭环脚本](../closed_loop.py)每次预测 50 组关节角与开度，整段预检后只用前 10 组，每隔 0.5 仿真秒重新观测。左臂保持停驻。[PolicyDriver](../../../vla/rollout.py)将目标送到[仿真控制器](../../../g6_live.py)。控制器按 20 Hz 采样，在 240 Hz 物理步内线性插值并用 PhysX 的 `set_dof_position_targets` 写入目标，渲染目标为 60 Hz。夹持力度设为 20%。该路径无需 ROS 2、厂商驱动或真机控制柜。示范采集可用 IK，模型自主测试直接预测关节目标。

全程沿用[净距检查](../../../calibration/SAFETY.md)，桌面净距大于 10 mm，双臂及非相邻臂段净距大于 20 mm。预检或反馈异常会拦截整组指令并停止，禁止自动恢复。仿真记录不能作为真机放行依据。

## 实验设计

- 从原 90 条训练轨迹中选择 18 个站立位置。补采高度偏高 20 条、水平偏移 10 条、提前闭爪后重开 10 条、到位后延迟闭爪 10 条。人为扰动只用于产生初始偏差，`signals.npz` 中的 `expert_mask` 标明接管后可监督的动作。50 条共 11,830 个可监督动作。
- 两组从同一个 [recovery/mixed](../run/recovery/mixed/summary.json) 权重出发，沿用归一化，使用相同种子和新建 AdamW 分别训练 600 步。训练视觉连接层和动作专家，冻结视觉主干和语言主干。每批 16 个窗口中，10 个取自原示范，2 个取自上一轮纠偏，另 4 个按起点和时间配对。普通续训使用原始站立示范，站立纠偏使用新增示范。每批这 4 个窗口有 3 个重点覆盖纠偏起始段。
- 测试保留原 10 个训练起点和 10 个留出起点。续训前在这 20 个起点上的数据沿用上一轮记录。新增 8 个站立测试位置在训练前固定，互相及与原 20 个站立位置相距至少 17 mm，朝向固定为 90°。每版每点运行一次，原留出组曾用于选模。
- 主指标是玩偶中心投影在贴纸内、落桌稳定、最后半秒脱离夹爪且无违规。另列原严格指标，包含双指接触且抬升超过 55 mm 至少 4 帧、末帧开度超过 140 mm 等要求。开度首次降至 45 mm 时的高度误差仅用于事后诊断。详见[评分](../sim_results.py)及[几何计算](geometry.py)。

## 本轮结果

| 放稳次数 | 续训前 | 普通续训 | 站立纠偏 |
| --- | --- | --- | --- |
| 新增站立位置 | 0/8 | 0/8 | 0/8 |
| 原站立位置 | 0/4 | 0/4 | 0/4 |
| 原躺姿位置 | 14/16 | 13/16 | 14/16 |

84 条自主评测记录中没有安全拦截。原 20 个起点中，三版严格通过次数依次为 7、4、4。当前证据不支持用纠偏版本替换原模型。

新增站立测试中，三版分别有 2、3、5 次完整预测给出过不超过 45 mm 的开度，但滚动重规划选出的所有目标开度均大于 45 mm。[202 号回放](../run/standing/results/clips/episode_202.mp4)中，纠偏版在第 3 秒预测第 5.4 秒的目标为 42.65 mm，到该时刻选用的目标为 124.04 mm。另 3 次纠偏版实测开度达到阈值时，抓取点比头部中心高 21 至 48 mm。开度阈值仅用于诊断，不能证明改变重规划周期就能解决抓取问题。

## 复现

在 `act_experiment/sticker_smol` 下操作，依赖已有的本地隔离环境、标定、场景、数据及上一轮权重。下面命令用于新的实验副本。已有权重和轨迹受防覆盖检查保护。发生拦截时停止，保留记录并检查原因。

```bash
./standing/run.sh fresh
./standing/run.sh collect {100..149}
./standing/run.sh audit
./standing/run.sh report --cases
REC_MODEL=control ./standing/run.sh train
REC_MODEL=control ./standing/run.sh verify
REC_MODEL=mixed ./standing/run.sh train
REC_MODEL=mixed ./standing/run.sh verify
cmp run/standing/{control,mixed}/sampling.json
./standing/run.sh parent_sim {200..207}
```

下列命令分别设置 `REC_MODEL=control` 与 `REC_MODEL=mixed` 各执行一次。独立仿真实例可用 `SLOT=B` 与 `SLOT=C` 分开工作目录，并将同一组编号拆为前后两半。

```bash
export REC_MODEL=control
./standing/run.sh fresh_sim {200..207}
./standing/run.sh validation_sim {20..24} {75..79}
./standing/run.sh train_sim 30 41 27 8 4 90 86 92 73 94
```

三版结果就绪后，执行 `./standing/run.sh report` 复核权重、起始位置、控制配置和物理记录，并生成逐条对照及回放。报告与同目录的 `clips` 一起保留。
