# G6 / C6 右臂遥操求解器对比

本机依赖已准备好。以下命令在 CGxi 目录执行。本页的 live 入口连接头显，只驱动 Isaac Sim。控制柜参数保持原样。

| 用途 | 命令 |
|---|---|
| 用 MoveIt Servo 与厂家 KDL 配置遥操仿真 | `./sim_ros2/run.sh pico-servo-live` |
| 用 XRoboToolkit 示例的 Placo 任务遥操仿真 | `./sim_ros2/run.sh pico-placo-live` |
| 用 Isaac Sim 5.1 的 Lula RMPflow 遥操仿真 | `./sim_ros2/run.sh pico-rmpflow-live` |
| 用 RMPflow 组合参数遥操仿真 | `./sim_ros2/run.sh pico-combined-live` |
| 在 Isaac Sim 复核四种算法 | `./sim_ros2/run.sh official-check` |
| 用理想反馈快速比较四种算法 | `./sim_ros2/official/run.sh` |
| 核对坐标链、输入、求解器和异常处理 | `./sim_ros2/official/run.sh --test` |

一次开一个入口。在头显中连接 XRoboToolkit，开启 Controller 和 Send。先松开侧键，等窗口显示连接成功。默认起点为闭爪。普通 Placo 和 Servo 模式需握右侧键并扣紧扳机匹配当前开度，显示 FOLLOW 后平移和转腕。普通 RMPflow 以及指定只读快照的 Placo、Servo 模式固定夹爪开度，直接握右侧键接管，忽略扳机。松侧键保持，重新握住时从新位置接管。平移和转腕读取面板保存值，本次均为 100%。仿真按 20 Hz 同步提交手臂和夹爪，240 Hz 插值、物理步进和反馈检查，渲染目标 60 Hz。已标定的平移使用桌面两轴，组合模式和固定开度模式优先用握键瞬间的头显朝向，未收到 Head 时用仿真视角。真机记录重算时使用记录中的头显方向和该次倍率。

### 组合模式的夹爪控制

在 `pico-combined-live` 中，握住右侧键就能平移和转腕。右扳机按比例控制 AG-105，松到底张开约 145 mm，扣一半约 72.5 mm，扣到底闭合。松开侧键同时保持手臂和夹爪。若重新接管时扳机位置与开度不符，手臂仍可跟随，夹爪保持到扳机经过面板提示的百分比，避免意外放开物体。姿态平滑只处理手柄位姿，扳机和侧键读取原始值。

组合回放 `pico-combined-check CLIP` 使用相同映射。要复现之前仅控制手臂的组合实验，请在命令前加 `PICO_SIM_FIXED_JAW=1`。

### 可选的手柄轨迹平滑

实时仿真遇到手柄位姿跳变或数据超时，会取消未完成的插值并保持已下发的姿态和开度。继续握住侧键，数据恢复连续后会以当前手柄和机械臂位姿为新起点，直接跟随后续动作，不补走中断期间的位移和转角。松开侧键则保持。跳变数值写入 `PICO_INPUT_HOLD` 日志。碰撞预检和执行反馈检查仍生效。

组合入口 `pico-combined-live` 和 `pico-combined-check CLIP` 同时启用手柄平滑、每次接管时的 J1 软参考、关节空间权重 250、可操作度调节，以及仅在当前仿真场景生效的 J5 十倍阻尼。可用下文的 `PICO_SIM_START` 指定离线起点。

在项目根目录使用 `PICO_SIM_SMOOTH=1 ./sim_ros2/run.sh pico-rmpflow-live`。Placo 和 Servo 的仿真入口也能使用同一开关。默认关闭，仅影响手柄位姿，不改变按键、倍率、规划频率、驱动阻尼或真机入口。

[平滑器](../pico_smoothing.py)在原始输入校验后按手柄时间戳逐帧更新。位置以 18 ms 为基础时间常数，离滤波结果越远时平滑越强，时间常数逐渐接近 123 ms。旋转沿四元数短弧单独平滑，时间常数 14 ms。松开侧键会清空状态，重新接管从当前手柄位姿开始。原始记录保留在 `pico.frame`，滤波结果在 `pico.filtered_pose`。

[两次跳变的目标曲线](../preview/C6_PICO_smooth.png)来自七段 PICO 记录的配对仿真。实验沿用[可操作度优化回放](../preview/C6_manipulability.md)和原 J5 阻尼，两个倍率均为 100%。共 943 个周期，每组保留原始手柄目标，按同一时刻的 PhysX 反馈计算误差。平滑前后位置均方根误差为 27.92 和 28.85 mm，姿态为 5.67° 和 5.75°。第 4 段仍有 25 个周期单侧指垫接触玩偶。

对每段原始位姿按设备时间插值，以最小均方差拟合滤波引入的等效时移。第 1 到 7 段平移分别为 13、13、38、14、13、13、73 ms，旋转为 8～9 ms。这些值只描述滤波影响。第 3、7 段的最大相邻位置目标差分别从 95.1、205.1 mm 降至 29.0、73.1 mm。若追踪持续偏移，平滑后的目标仍会追向偏移位置。平滑无法确认追踪是否可信，也无法消除[仿真驱动振动](../preview/C6_J5_jitter_research.md)。

### 复现只读快照起点

已有 PC Service 时在单独的终端执行以下命令。仿真只取已保存的六轴起点和开度。起点经过工位净距和 PhysX 反馈核验，运动通过独立 ROS 仿真通道下发。若要换算法，先在界面点 End session，再运行另一条命令。

```bash
export PICO_SIM_START="$PWD/.isaacsim-local/pico-c6/listen.JtBPQAk5/reset-002/session.json"
export PICO_SIM_ATTACH=1
./sim_ros2/run.sh pico-placo-live
# ./sim_ros2/run.sh pico-rmpflow-live
```

这份本机记录来自 2026-12-16 18:19:56 的只读会话，张爪约 145 mm，固定规划 TCP 沿用闭爪指尖中点。张爪指尖的实际中心在起点高约 28 mm。更换设备或清理缓存后可选另一份 shadow 会话。没有运行中的 PC Service 时取消 PICO_SIM_ATTACH 即可由脚本启动。

## 使用了哪些官方资源

- [厂家 G6 模型](../../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/my_robot_description/urdf/G6.urdf)和 [MoveIt 配置](../../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_moveit_config/config)用于同一台 C6。保留六个关节名、机械臂碰撞网格和 test_group，按实测 DH 生成临时关节变换，把规划末端延长到闭爪金属指尖中点。行程与角速度同时受模型和控制柜读回值约束。原版 URDF 与 SRDF 保持原样。
- [XRoboToolkit 官方 Python 示例](https://github.com/XR-Robotics/XRoboToolkit-Teleop-Sample-Python/blob/79e5cb8a56e3455515ce1b476e993c764ec58739/xrobotoolkit_teleop/common/base_teleop_controller.py)提供固定基座、末端位姿与可操作度软任务的做法。这里用 Placo 0.12.0 实现，权重分别为 1 和 0.01。保留项目的手柄接收、坐标标定和离合逻辑。每次求解前都交叉验证指尖正运动学。见 [XR Robotics 许可](XR-Robotics-LICENSE.txt)。
- [MoveIt Servo Humble](https://moveit.picknik.ai/humble/doc/examples/realtime_servo/realtime_servo_tutorial.html)使用 2.5.10 的 C++ 库、厂家 kinematics.yaml、KDL 插件和 Butterworth 平滑器。启动时校验插件及规划组。隔离节点每次收到关节反馈就刷新场景，Python 核对场景已接收该姿态，再发一个 Twist，读取一组 JointTrajectory。控制柜透传和厂家整段轨迹执行节点都不在这个仿真回路里。
- [Lula RMPflow 适配](rmp_worker.py)使用 Isaac Sim 5.1 内置的 Lula。六轴控制参数以安装包中的 UR5e 示例为起点，采用 CGXi 的关节、实测几何和角速度上限。每 50 ms 从实测关节状态出发，积分 12 步，每步 1/240 秒。仿真用 66 个近似球和桌面障碍计算排斥，另有独立净距检查。关节空间吸引目标每帧更新为当前姿态，靠近关节极限时策略仍可能主动偏转。
- MoveIt 场景使用厂家机械臂碰撞几何，工位、相机、工具和手指由项目的完整几何检查覆盖。每组候选都先检查插值全段和实测状态，继续执行 PhysX 和 ROS 反馈校验。失败不切换到其他算法继续运动。比较程序将各算法作为独立试验。

## 2026-12-16 的结果

[PhysX 测量](results/isaac.json)使用 [PICO 片段](../ik_sample.json)的相对位移和转角，将起点统一到工位坐标 (100, −400, 1000) mm。每种算法 52 组目标，含末尾 1 秒保持。另有各 48 组起点复位和稳定采样。总计 400 组 ROS 收发，4800 个物理步，最小桌面净距约 199.96 mm。

| 算法 | 估算位置滞后 | 位置均方根误差 | 姿态均方根误差 | 保持末帧位置误差 | 关节指令加速度峰值 | 单帧求解往返 P95 |
|---|---:|---:|---:|---:|---:|---:|
| 当前插值逆解 | 52 ms | 6.96 mm | 0.131° | 0.05 mm | 456°/s² | 1.67 ms |
| Placo | 57 ms | 7.59 mm | 0.127° | 0.68 mm | 370°/s² | 1.35 ms |
| Servo + KDL | 89 ms | 11.70 mm | 0.142° | 0.06 mm | 215°/s² | 2.60 ms |
| Lula RMPflow | 186 ms | 23.38 mm | 0.281° | 0.20 mm | 123°/s² | 1.22 ms |

位置滞后取 0 到 300 ms 内使目标与反馈均方误差最小的时间平移量，使用线性插值，仅适用于所测片段。误差按本帧下发前的 PhysX 关节反馈做正解，与本帧目标比较，包含跟随滞后。加速度由 50 ms 关节目标二阶差分得到。往返耗时含进程通信，Servo 的场景同步和 Twist 至返回关节指令的 P95 分别为 1.14 ms 和 0.52 ms。各项分位数独立统计。数据不含头显无线传输或真机响应时间。

另用两次大幅转腕的真机记录做运动学筛查。按原时间戳找到当时发点所用手柄帧，保留原起始关节角、初始夹爪开度和输入顺序，每步假设上一指令已到位。数字为从零开始的拦截索引。Servo 的状态消息反映前一计算周期。不同长度的片段不能直接用全段平均误差排名。

| 记录 | 当前算法 | Placo | Servo + KDL | RMPflow |
|---|---|---|---|---|
| [第一轮](results/wrist-001.json) | 29，奇异位姿 | 35，上臂与夹爪摆杆净距 17.48 mm | 29，奇异位姿停机 | 31，单步关节速度超限 |
| [第二轮](results/wrist-002.json) | 55，奇异位姿 | 45，指尖垫至桌面 8.05 mm | 1，关节边界停机 | 58，上臂与夹爪摆杆净距 19.93 mm |

两轮均未完整通过。当前结论只适用于仿真和离线筛查。第二轮 J4 起始约 359.70°，后续应优先验证起始腕部姿态、旋转范围和可达性。

## 复现

每轮结果位于命令输出的目录。运动学筛查碰到不可行目标时保留 scores.json 并返回非零退出码。对比大幅转腕用以下命令，支持含 session.json、buttons.jsonl 和 trace.jsonl 的单次握键记录。

```bash
./sim_ros2/official/run.sh --recording .isaacsim-local/pico-c6/listen.BohLK6tZ/reset-001
./sim_ros2/official/run.sh --recording .isaacsim-local/pico-c6/listen.BohLK6tZ/reset-002
```

两次握键的合成回放包含平移、转腕、释放和重新接管。三个入口均通过 241 个输入帧、142 次 ROS 交换、1704 个物理步。闭爪保持，第三方求解器只负责手臂。

```bash
unset PICO_SIM_START PICO_SIM_ATTACH
python3 -B sim_ros2/official/grip_test.py > .isaacsim-local/official/grip.jsonl
./sim_ros2/run.sh pico-servo-check .isaacsim-local/official/grip.jsonl
./sim_ros2/run.sh pico-placo-check .isaacsim-local/official/grip.jsonl
./sim_ros2/run.sh pico-rmpflow-check .isaacsim-local/official/grip.jsonl
```

依赖放在 `.isaacsim-local/official`，使用独立 Python 和断网的 Jammy / Humble 子进程。换机重建运行 `./sim_ros2/official/setup.sh`。本机使用 Ubuntu amd64、系统 Python 3.12、uv、bubblewrap、已存在的 Ubuntu 和 ROS 签名密钥与 Isaac Sim 5.1。脚本仅下载并在项目内解包和编译，不执行系统安装。仅改 C++ 节点时运行 `./sim_ros2/official/build.sh`。

日志中 KDL 会提示不使用固定基座的惯量，节点退出时部分 Humble 插件会提示未卸载。这两条提示在本次成功回放中均出现。若看到反馈不匹配、求解失败或净距不足，查看对应输出目录的 servo.log、placo.log 与 ROS 采样记录。
