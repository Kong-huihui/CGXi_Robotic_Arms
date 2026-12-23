# LeRobot ACT 双臂交接实验

[离线报告](output/report.html) · [侧躺录像](output/act/side/fixed.mp4) · [两次换位同步录像](output/comparison.mp4) · [原始统计](output/act/summary.json)

单任务为左臂抓取黄色毛绒玩偶、空中交接、右臂在固定目标直立放下。采用 [Hugging Face LeRobot ACT](https://huggingface.co/docs/lerobot/act) 0.3.4 的 `ACTPolicy`，本机代码版本记录在 `output/lerobot_revision.txt`。本实验使用视觉和本体状态，不输入语言，未训练 SmolVLA。仅在 Isaac Sim 5.1 测试。

## 本次结果

| 测试条件 | 交接 | 结果 |
| --- | --- | --- |
| 原有 4 个留出起点 | 4 次完成 | 4 次通过，平均误差约 1.71 mm |
| 直立，左移 50 mm | 已完成 | 7.32 mm，超差，Y 偏差 −7.28 mm |
| 直立，左移 30 mm | 已完成 | 0.76 mm，通过 |
| 默认位置，向左侧躺 90° | 未抓起 | 未检测到机械臂与玩偶接触 |

三个附加场景各测一次，权重相同。玩偶在桌面上的默认坐标为 (−148, −272) mm，目标 (205, −272) mm。训练起点 X 介于 −179 和 −119 mm。16 条训练示范都从直立开始。用原模型 TinyVLA 的既有仿真记录对照时，须注意其重规划频率为 1 Hz，ACT 为 20 Hz，不能把差异完全归因于架构。

侧躺时围绕身体参考点整体旋转主体和四个弹簧连接部件，在桌面上自然落稳。USD 玩偶原点在脚底，`centre_start_mm` 表示距脚底 93 mm 的身体参考点。侧躺后的碰撞体高 76 mm，左指垫中点最低距桌面 173.73 mm。录像第 9.40 秒可见夹空。该次不以脚底到目标的距离评价放置。侧躺测试保留全部 540 个控制点，直立测试可提前终止未提起的尝试。

通过要求玩偶先由左爪提起、双爪在空中共同接触至少两个采样点、右爪独立搬运、松开后直立且距目标小于 5 mm。接触按最近 65 ms 内各指垫的有效 PhysX 接触报告统计。报告还检查接触顺序、末端无接触和最后 10 个采样点各方向位置变化小于 1 mm。

## 模型和数据

- 仅读取原有 `vla/data`，00–15 训练，16–19 留出。用本目录的适配脚本将 NumPy 数据交给 LeRobot，跨轨迹的动作使用填充掩码。附加测试不参加训练。
- 三路 RGB 为顶部、左腕、右腕，256 × 160 缩至 96 × 64。状态与绝对目标均为 14 维，左右臂各 6 个关节角度和 1 个夹爪开度，单位为度和毫米。录制用的固定观察相机和玩偶位姿均不输入模型。
- 冻结 ImageNet ResNet-18，ACT 使用 192 维、6 个注意力头、3 层编码器、1 层解码器、16 维潜变量。批量 96，训练 45 轮，共 4050 次更新。每次预测 40 步，使用 LeRobot 内置时间集成，系数 0.01。
- 独立进程用 `from_pretrained` 严格加载 `output/act/pretrained_model`，每 50 ms 调用 `select_action`。同步规划 20 Hz，物理步进 240 Hz，渲染 60 Hz，录像 20 fps。沿用原场景的 20% 夹力设置。

## 本机复现

在项目根目录运行。已存在独立环境和训练权重，只重看录像可直接打开报告。只复测侧躺时运行 `./act_experiment/run.sh side` 即可。下面完整流程会覆盖本实验对应输出，重新训练后应重新运行全部测试。

```bash
./act_experiment/run.sh check
./act_experiment/run.sh train
./act_experiment/run.sh evaluate
./act_experiment/run.sh rollout
./act_experiment/run.sh shifted
./act_experiment/run.sh near
./act_experiment/run.sh side
./act_experiment/run.sh report
```

仅在首次创建且本目录没有 `.env` 时执行 `./act_experiment/setup.sh`。它从本机已有 LeRobot conda 环境、可编辑安装的源码和已缓存的 ResNet-18 权重复制独立副本。可用 `LEROBOT_ENV` 指定源环境，用 `ISAACSIM_DIR` 指定 Isaac Sim。依赖本机的 bubblewrap、FFmpeg 和 Noto CJK 字体。

启动脚本通过 bubblewrap 断网运行，项目、原始数据、Isaac Sim 和独立环境均只读，缓存、临时文件及输出仅放在本目录的 `work/` 和 `output/`。场景改动只在内存中生效。未修改已有代码和场景，未推送 GitHub。
