# C6、ROS 2 与 Isaac Sim 抓放采集交接

[返回项目结论](../README.md) · 这是 12 月 12 日的阶段记录。后续真机抓放、相机与批量验证进度见项目首页，部分旧画板和 SDK 资料未随当前项目保存。

更新日期：2026-12-12（Europe/Berlin）

目标是在 Isaac Sim 上联调「电脑发点 → ROS 2 规划 → 机械臂执行 → 状态回传」，随后用实机采集固定工位抓放数据，比较仿真与实机的跟踪延时、抓取位置和夹爪状态。

## 当前进度

| 项目 | 已确认 | 待确认 |
| --- | --- | --- |
| C6 实机 | Linux 经 Windows SSH 反向转发连接控制柜，可以在线下发并读取六轴实际关节角 | 控制柜固件版本对应的在线插值周期、缓存策略及超时行为 |
| ROS 2 画板 | `c6-online` 实机链路已有日志，`mock-online` 已跑通网页到 ROS 2 的正方形输入与模拟轨迹回传 | Isaac Sim 六轴执行与反馈还未接入现有画板 |
| Isaac Sim | 服务器已有 Isaac Sim 5.1.0 和可驱动的 **G6 + LB80 + AG-105** 模型，交付目录有夹爪开度、夹持接触与腕部力矩的验证记录 | 资产底座是 G6，实机是 C6。关节零位、轴方向、速度限位、末端位置和工具尺寸需要逐项核对，再用于 C6 定量对比 |
| 抓放采集 | 已有六轴读取入口、夹爪实际开度和夹持状态读取入口 | 抓取 TCP、相机与反馈同步、持续采集器、示教动作记录和首条完整演示 |

Isaac Sim 模型和脚本位于 [仿真交付目录](../isaacsim-handoff/README.txt)，已有自检结果见 [verification.txt](../isaacsim-handoff/verification.txt)。本报告引用已有验证记录。

## 实机链路与实测频率

```text
Windows 网页约 20 Hz 采样笛卡尔目标
  → Linux ROS 2，传 PoseStamped 或 Path
  → c6-online，按 0.65 mm 细分法兰路径并求 IK
  → SDK 同步 RPC，每次下发 1 个六轴关节目标及对应法兰位姿
  → C6 控制柜在线透传，滤波、插值和执行
```

控制柜 LAN 为 `192.168.6.6:2323`，Windows 有线地址为 `192.168.6.10/24`，Linux SDK 使用 SSH 反向转发的 `127.0.0.1:12323`。网页使用单独的 SSH 正向转发。`17894` 在曾检查的 SSH 配置中转到 Windows 的 `127.0.0.1:7890`，用途与机械臂隧道不同。

| 测量 | 实测结果 |
| --- | --- |
| 网页输入 | 拖动时约每 50 ms 取一个点，拐角和松手补点会改变这个节奏 |
| 实机在线下发 | 平均 30.47 次/秒，RPC 往返中位数 30.27 ms、P95 45.45 ms。1,808 次成功应答中有 420 个运动目标、1,388 个保持点 |
| 画板末端反馈 | 相邻返回间隔中位数 121.35 ms，约 8 Hz |
| 独立六轴只读 | 一轮手动运动中约 44.4 Hz，静止约 50.1 Hz。运动段 843 组，间隔中位数 20.2 ms、P95 35.4 ms、最长 81.0 ms |
| 六轴采样结束 | 全轮成功 2,177 组。末尾连续 5 次返回 `4`（返回结果无效），随后正常释放会话，具体原因未定位 |

SDK 下发成功代表 RPC 成功。运动何时开始、何时停稳，需要看实际状态。以上是既往测试结果，持续吞吐和当日链路状态仍应在采集前检查。原始资料见 在线延时汇总（原文件 `cgxi-c6-readonly/c6-latency-20261209.cmI2Ib/summary.txt`，当前目录未收录）、延时分析（原文件 `cgxi-c6-readonly/c6-latency-20261209.cmI2Ib/delay-analysis.txt`，当前目录未收录）、六轴 CSV（原文件 `cgxi-c6-readonly/c6-joint-rate-nzrVWfxg/joints.csv`，当前目录未收录） 和 六轴会话日志（原文件 `cgxi-c6-readonly/c6-joint-rate-nzrVWfxg/session.log`，当前目录未收录）。

### 控制柜插值和仿真精度

SDK 手册 §3.2.5.3 确认 `moveType=0`、`runControl=2` 的在线透传会滤波和插值。手册的 2 ms 要求对应 `runControl=3` 的离线透传。公开资料未给出在线模式的算法或执行周期，也未确认 `cr_get_jointTargetPos` 返回的是外部目标还是插值后的内部目标。厂商答复应以控制柜固件版本及在线透传模式为准。见 Python SDK 手册（原文件 `CGXi-协作机器人-sdk使用手册（Python）-v2.60b.pdf`，当前目录未收录） 和 在线下发代码（原文件 `cgxi-c6-readonly/cartesian-drawing/c6_online.py#L239`，当前目录未收录）。

第一版仿真可以使用 Isaac Sim 的关节位置控制，先验证接口。进行 sim-to-real 对比时，向两边回放同一组带时间戳的六轴目标，比较抓取时的 TCP 位姿、进入抓取容差的时间、跟踪误差和停稳时间。固定工位若采用到位后闭爪，重点关注到位判据。若边走边夹，闭爪时刻的跟踪差会直接变成空间偏差。

## 如何复现和接入 Isaac Sim

查看已有模型的夹爪和腕部传感器自检。在服务器执行：

```bash
cd ~/isaacsim-handoff
./run.sh --verify
```

自检脚本默认选 NVIDIA L20，已有通过记录包含 `AG105_VERIFIED`。桌面会话可打开 `CGXi_G6_LB80_AG105_Driven_IsaacSim.usd` 后点 Play。模型的开度换算和力设定是仿真假设，实机指尖夹力仍待校准。

仅检查网页和 ROS 2 末端跟随时，在 Windows PowerShell 执行：

```powershell
ssh -F none -t -o ExitOnForwardFailure=yes -L 127.0.0.1:18776:127.0.0.1:18776 siyu@10.249.26.229 /home/siyu/cgxi-c6-readonly/cartesian-drawing/web --backend mock-online --port 18776
```

打开终端打印的完整 URL，保留 `#` 后的会话令牌。点「启用跟随」并画一笔可看到模拟末端反馈。这个后端只模拟末端跟随。见 画板 README（原文件 `cgxi-c6-readonly/cartesian-drawing/README.md`，当前目录未收录）。

接 Isaac Sim 的实现顺序：

1. 在仿真侧为机械臂配置 Action Graph。订阅 `/sim/joint_command`（`sensor_msgs/JointState`），用关节名和目标角驱动 Articulation Controller，发布 `/sim/joint_states`。在同一仿真 ROS 域验证双方能互相发现。见 [Isaac Sim 5.1 ROS 2 关节控制](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/ros2_tutorials/tutorial_ros2_manipulation.html)。
2. 在 Linux 添加仿真后端，把现有六轴目标从 SDK 下发改接 ROS 发布，并将角度转换成弧度。用一组已知关节角检查对应关节、正负方向、零位和反馈，再回放多点序列。现有正逆解和初始化直接依赖 C6 SDK，完整脱机运行还要用本地模型替换这些依赖。
3. 联调通过后记录实际发送和仿真反馈。接口复现阶段可按既往下发时间戳回放，物理步长单独配置。C6 的已保存 DH 数据可用于离线 FK/IK 对照，但图形资产、碰撞网格和关节驱动参数仍要按实机比对。见 C6 几何数据（原文件 `cgxi-c6-readonly/c6-drawing-start-20261209.6fijiv/geometry-read-only.json`，当前目录未收录）。

## TCP、IK 与首轮抓放采集

- **工具 TCP。** SDK 正逆解使用法兰位姿。此前一次只读记录中活动工具 `TCP_1` 的六项偏移为零，当前配置需要复核。抓放 TCP 建议设在实际夹持区域中心，绘图 TCP 设在笔尖。标定可在示教器操作，也可让同一个工具点以多个朝向对准固定参考点，记录关节角后在 Linux 离线计算。画板应显式应用法兰与工具之间的变换。见 TCP 读取日志（原文件 `cgxi-c6-readonly/c6-ik-readonly-20261209.yrF7DA/read-only.log`，当前目录未收录）。
- **已复现的 IK 问题。** 上抬 50 mm 时，厂商 SDK 对终点单独求解也返回 `1`，本地数值 IK 可以求出全部 77 个细分点。左移曾在首个细分点附近失败，本地从原姿态只算终点也未找到解。后者仅说明当前求解未成功。更换工具 TCP 或起始姿态后应重新计算。见 只读求解日志（原文件 `cgxi-c6-readonly/c6-ik-fallback-20261209.G7RjFJ/read-only.log`，当前目录未收录）。
- **夹取判定。** AG-105 反馈 `2` 表示检测到夹物，`1` 表示到达目标位置，`3` 表示掉落。现有代码区分 `caught` 与 `reached`。固定工位先用到位后闭爪、确认夹住后试提的流程。试提用视觉确认物体离开台面，搬运中记录掉落和超时。位置值与夹持力分开记录。见 夹爪接口代码（原文件 `cgxi-c6-readonly/cartesian-drawing/c6_backend.py#L375`，当前目录未收录）。
- **录制结构。** 每一串抓放记为一条演示。保存相机帧、六轴实测关节角、夹爪实际开度与夹持状态、可用的六维力／力矩及各自时间戳。单独保存规划目标、实际下发的动作和返回码。仪器时钟能同步时保留设备时间戳，同时记录主机单调时钟的请求和接收时刻。可先用 30 Hz 作为对齐网格，保留原始样本并标记缺测，便于后续改采样率。

首轮验收从静止录制开始。确认能按时间回放各数据流，再由现场人员示教一条「接近 → 夹紧 → 试提 → 搬运 → 放下 → 松爪 → 撤离」的固定工位流程。回放确认物体确实被提起并落入目标区，再标记成功、夹空、掉落或超时。若数据用于训练，首轮就要检查能否记录操作者实际发出的动作。只读到反馈的演示应标为状态轨迹。
