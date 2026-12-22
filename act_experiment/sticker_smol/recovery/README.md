# 单右臂 SmolVLA 接近阶段纠偏

[自主执行对照和专家接管回放](../run/recovery/results/report.html) · [合格轨迹清单](../run/recovery/results/manifest.json) · [逐条评分](../run/recovery/results/comparison.json)

本轮只在断网 Isaac Sim 中采集和验证。原始数据、权重、控制与评分代码以只读方式使用。相机仍为顶部和右腕，输入六个关节角、两幅 RGB 和原姿态提示，模型输出六个关节角与连续开度。专家能读取模拟器的玩偶位姿，策略进程收不到这些信息。计划点 20 Hz，物理和插值 240 Hz，渲染 60 Hz，夹持力度 20%。不连接真机。

## 采集

这是一次参考 DAgger 的接管采集。初始策略为去掉开度输入的第 12 轮模型。每 10 步以最新观测预测 50 步，执行前 10 步。只从原 90 个训练起点中选取 20 个不同起点，每种姿态四条。10 条仅使用策略自然产生的偏差，另 10 条在最后一段接近过程中，给第一关节目标平滑叠加正负 1.5 度的扰动，各五条。

在第 40、50 或 60 个控制点下发前接管。未接触、玩偶平面位移不超过 2 毫米时，按当前玩偶中心重新计算 IK。用实测状态和已缓冲目标决定衔接长度，从待执行目标平滑衔接到专家下降段的第 56 点并重新张开夹爪，继续执行抓取、搬运、放下和撤离。每次下发前整段预检，执行中检查真实反馈。拦截后当前进程停止，不恢复。采集时另有 4 个独立起点排除，1、11、31 的预测触发净距拦截，86 在接管前已接触。保留于 run/recovery/results/rejected_*.log。替补从其他训练起点独立启动，未放宽任何净距阈值。

每个 run/recovery/cases/episode_NNN 目录保留原始帧 rgb.npy、同步记录 signals.npz 和验收信息 episode.json。只有严格验收通过的样本才进入清单，expert_mask 标记可用的专家后缀。训练读取后缀后再构造预测窗口，因此自主接近和人工扰动均不作为专家动作，窗口不会跨轨迹，末尾填充不计入损失。此轮不覆盖抓空重试、夹持后滑落或重新定位已移动的玩偶。原有观测范围内只有成功示范，不能由本次对照单独确定误差累积的因果贡献。

## 等步数对照

两版都从同一第 12 轮权重开始，新建 AdamW 优化器，各更新 500 次，每批 16 个起点。每批前 12 个来自随机原训练示范，后 4 个使用同一组起点编号，两版的采样记录须完全一致。纠偏版 mixed 从专家接管后的前 35 帧抽 3 个窗口，从整个专家后缀抽 1 个。对照版 control 在对应原始示范中按衔接结束时刻对齐取样。两版的控制频率、语言、视觉处理、解码噪声和模型结构相同。保留训练视觉连接层和动作专家，冻结视觉和语言骨干。两版都沿用父模型的归一化参数，训练期间不使用留出示范。训练后重载权重验证一次，不根据验证成绩挑选轮次。

选定权重在 run/recovery/mixed 和 run/recovery/control 下的 tuned.safetensors。它们只包含微调参数，需保留 models、run/no_gap 的权重与归一化文件。summary.json 中 selected_epoch 和评分中的 epoch 指父模型轮次，额外步数见 extra_updates。

## 复现与检查

在 sticker_smol 下执行。采集和训练有已完成目录保护。无需重新训练即可执行 audit、verify、report。若任何一次仿真被拦截，停止该次实验，不能重启或绕过拦截。

```bash
./recovery/run.sh audit
REC_MODEL=mixed ./recovery/run.sh verify
REC_MODEL=control ./recovery/run.sh verify
./recovery/run.sh report --cases
./recovery/run.sh report
```

全新实验的采集入口为 SLOT=B ./recovery/run.sh collect 加训练起点编号，完整设计见 design.py。验收通过后，分别设置 REC_MODEL=mixed 和 REC_MODEL=control 运行 ./recovery/run.sh train 及 verify。仿真使用 validation_sim 或 train_sim 加编号，留出组按 20 21 22 23 24 和 75 76 77 78 79 两批运行，训练抽样按 30 41 27 8 4 和 90 86 92 73 94 两批运行。两组模型都使用模型自主执行，禁用 IK 接管和外加扰动。对照沿用原模型自主演示的 20 条记录。留出组未参与此轮训练，但曾用于之前选模，且每个起点每版只执行一次。
