# 长广溪 G6 的 ROS 2 Humble v1.3b 控制路径

[返回项目结论](../README.md)

本文依据项目中的 [随包手册](../ROS2-humble-v1.3b/CGXi-协作机器人-ROS2使用手册-20250305.pdf)、[源码](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src) 和离线测试。下文对厂商原版节点的测试未连接真机，控制柜内部执行周期和滤波行为尚未实测。

2026-12-13 另用本机 ROS 2 节点和随包 SDK 在右侧 C6 完成 J6 单点试动。详见[真机回读、运动记录与适用范围](../calibration/c6_ros2/README.md)。电脑以 20 Hz 复核关节和夹爪反馈，控制柜负责单点插补。

## 两种真机入口

| 入口 | 输入与处理 | 适用范围 |
| --- | --- | --- |
| [cgx_driver](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/cgx_driver/src/cgx_driver_node.cpp#L15) | 关节运动 `cr_moveJ`、`cr_move_joint`，直线运动 `cr_moveL`、`cr_move_line`，点动 `cr_moveJog`。请求可指定关节或基坐标系、速度、加速度和过渡参数。 | 节点每次请求都建立连接，成功后断开。没有按时间执行连续点流的逻辑。 |
| [robot_arm_control](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/src/moveit_controller.cpp#L22) | 接收 `/test_group_controller/follow_joint_trajectory` 的整段关节轨迹。节点先插值，再把角度逐点交给 SDK。 | 配合 MoveIt 规划。节点每 100 ms 发布一次 `/joint_states`，这个 10 Hz 是关节反馈频率。 |

随包手册第 2.1.2、2.2.4 节说明两个服务端不能同时启动。第 2.2.3 节介绍 MoveIt 与 Gazebo 的联合仿真。

## 谁做 IK

- [my_robot_description](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/my_robot_description/urdf/G6.urdf) 提供单台 G6 的模型。[robot_moveit_config](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_moveit_config/config/multipleshapes.srdf#L13) 的规划组为 `test_group`，从 `G6_base` 到 `G6_link6`。该配置没有包含本项目双臂的安装变换、LB80、AG-105 和指尖中心偏移。
- 给 MoveIt 末端位姿目标时，可由 [KDL 插件](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_moveit_config/config/kinematics.yaml#L2) 求逆解。给动作服务器的已经是关节轨迹，节点将弧度转换成度。
- [SDK 头文件](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/include/cgx_driver/robotapi.h#L868) 另有正解 `cr_kineForward` 和逆解 `cr_kineInverse`。逆解输入为末端位姿和参考关节角，单位为毫米、度，输出六个关节角。随包 ROS 2 节点未将其单独封装成服务。

## 谁插值，能否保留 20 Hz

1. [执行函数第 81–104 行](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/src/moveit_controller.cpp#L81) 在相邻关节点之间线性补 5 个点，每段分成 6 份。降速模式下，发送循环再将每份细分为 3 份。
2. [第 116–158 行](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/src/moveit_controller.cpp#L116) 每次调用 `cr_path_download` 只填一组关节角，采用 `moveType=0`。按 [SDK 参数定义](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/include/cgx_driver/basestruct.h#L778)，0 为透传，1 为样条，`moveTime` 仅在样条模式生效。因此不能从 `moveTime=2` 推算出 500 Hz。
3. 执行循环未使用 `time_from_start` 进行定时。20 Hz 规划对应每段 50 ms，若等时划分 6 份，每份约 8.33 ms。源码无法保证 120 Hz 发送或执行。监控节点里出现的 [50 ms 定时器](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/src/reduced_mode_monitor.cpp#L17) 用于检测降速模式。

### 离线复核

提取随包 `moveit_controller.cpp` 第 66–185 行的 `execute()`，保留 SDK 数据结构，替换 ROS 消息、动作句柄和 SDK 发送函数，在断网进程内记录调用。各点均提供六轴位置、速度和加速度数组，其余五轴保持 0°。下表反映上位机交给 SDK 的目标，无法据此测出控制柜的执行时间。

| 输入 J1 | 标注时间间隔 | 普通模式的 SDK 调用次数（仅计轨迹点） | 发出的 J1 目标 |
| --- | --- | ---: | --- |
| 0° → 6° | 50 ms | 6 | 0°、1°、2°、3°、4°、5° |
| 0° → 6° | 500 ms | 6 | 0°、1°、2°、3°、4°、5° |
| 单个目标 | 无 | 0 | 无 |

发送循环条件为 `i < interpolated_point_num - 1`，整段最后一点未发送。若按 20 Hz 每次提交一个单点动作，当前实现不会下发关节目标。代码还按位置数组的长度索引速度、加速度数组，仅填位置可能导致越界。另有一处需要厂商确认，示例把 `cr_path_action(..., 2)` 视为启动流模式，而 [同包头文件](../ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/include/cgx_driver/robotapi.h#L1915) 将 2 标为暂停。

## 本项目的仿真

[交接轨迹](../handoff.py#L18) 采用针对两臂安装姿态的几何逆解。[仿真执行层](../g6_live.py#L147) 默认每 50 ms 取一组双臂与夹爪规划点（20 Hz，上限 30 Hz），缓存一个周期，增加约 50 ms 的指令延迟。每个物理步前在相邻点之间线性插值。物理频率为 240 Hz，每个规划周期 12 步，渲染目标为 60 Hz，每帧 4 步。接触力按冲量除以物理步长换算，交接要求两臂同时夹持累计至少 50 ms。

用 `./run_g6_live.sh --handoff` 启动。执行脚本在当前会话设置步长，用 CPU 计算双臂物理、GPU 渲染。直接打开 USD 文件不会加载 Python 控制器。运行 `python3 -B g6_joints.py --status` 可以查看频率配置和关节角。以上频率按仿真时间计算，实际帧率受机器负载影响。仿真未接入厂商驱动，240 Hz 不能用于推算 C6 控制柜的内部周期。

用 `./run_g6_live.sh --handoff-check` 检查交接。27 秒仿真包含 540 组规划点、6,480 次物理步和 1,620 帧。以下结果来自同一条交接轨迹，按每秒 60 帧采样，第 10 至 14.25 秒统计玩偶相对规划 Y 坐标的最大偏差。

| 仿真设置 | 左臂提起阶段相邻帧六轴角速度变化均方根 | 玩偶最大横向偏差 |
| --- | ---: | ---: |
| 20 Hz 直接写目标，60 Hz 物理 | 62.079°/s | 25.990 mm |
| 20 Hz 规划，60 Hz 插值与物理 | 1.426°/s | 1.041 mm |
| 20 Hz 规划，240 Hz 插值与物理（CPU） | 1.055°/s | 0.224 mm |
