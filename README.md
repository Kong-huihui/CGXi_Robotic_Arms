# CGXi 机械臂项目结论与交接

**2026-12-22 · 实验 5G 与 Fast-RUA 27B**　[工位和基站使用说明](fast_rua_c6/rua5g/README.md) · [蓝块入盒实测](fast_rua_c6/rua5g/results-20261222.json) · [接入前两端源码说明](platform/README.md)

更新于 2026-12-17　·　[真机记录](calibration/c6_ros2/validation/nailong_20261217/README.md)　·　[100 条轨迹查看器](sim_ros2/preview/pick_100/paths.html)　·　[横梁相机预览](sim_ros2/preview/beam_camera_100/README.md)　·　[分区补测](sim_ros2/preview/grip_sites/README.md)

**右侧 C6 配合 AG-105 已完成一次奶龙从桌面到白纸的真机抓放。** 另有 100 个摆位各自通过一次 Isaac Sim 抓放回放。尚未做这 100 个摆位的真机批量验证，也未将它们采成 VLA 训练集。

## 真机验证到了哪一步

| 实验 | 已确认的结果 | 证据 |
|---|---|---|
| 空爪上移 10 cm | 标定正运动学换算的竖直位移约 100.00 mm，实测约 19.91 Hz | [两次静止回读对比](calibration/c6_ros2/validation/nailong_20261217/lift_100mm.json) |
| 俯趴夹持 | 指尖开度约 57.02 mm 时报告持物。该次未提起 | [腕部 RGB 与反馈](calibration/c6_ros2/validation/nailong_20261217/README.md) |
| 仰躺夹持 | 首次到 88.01 mm 只报告到位。随后分步闭合，目标 58 mm 时回读 58.86 mm，首次报告持物 | [首次试抓](calibration/c6_ros2/validation/nailong_20261217/first_attempt.json) · [逐步实验](calibration/c6_ros2/validation/nailong_20261217/face_up/README.md) |
| 仰躺抓放 | 搬运、释放和撤离均完成，无掉落报告。末尾静置期间进程中断，另行停止并确认静止、队列空、夹爪全开 | [真机摘要](calibration/c6_ros2/validation/nailong_20261217/transfer.json) · [放置后画面](calibration/c6_ros2/validation/nailong_20261217/placed.png) |

**待补测的是头部、肩颈、腹部。** [位置与预检](sim_ros2/preview/grip_sites/README.md)已记录三个候选位置，头部接近段做过仿真。该轮只有真机只读核对，未执行分区闭爪。此前 58.86 mm 是一次夹持的位置反馈，不能直接推算材料刚度或夹持力。

## 仿真与采集

| 主题 | 当前结论 | 详细文件 |
|---|---|---|
| 工位与坐标 | 桌面高 800 mm，左右臂安装面与横梁中心高 1340 mm。+X 沿桌前沿向右，+Y 向桌内。起点参考 XY 为 (−17, −335) mm，白纸中心 XY 为 (422, −335) mm | [P6 标定](calibration/README.md) · [桌面布局](sim_ros2/README.md) |
| 相机与左臂 | 横梁中央固定相机沿用腕部 D455 的 RGB 参数，俯角预设 34°，未做实物标定。左臂前伸固定，只作视觉背景 | [工位与视角](sim_ros2/preview/beam_camera_100/README.md) · [相机参数](sim_ros2/preview/beam_camera_100/camera.json) |
| 100 个摆位 | 横向总跨度 80 mm，沿桌面向内 160 mm。仰躺、俯趴与头朝左、右组合各 25 个，长轴相对桌前沿在 ±15° 内 | [场景表](sim_ros2/preview/beam_camera_100/poses.csv) · [03 号场景](sim_ros2/preview/beam_camera_100/03.usda) |
| 抓放轨迹 | 试提 15 mm，累计抬升 85 mm。100 条选定轨迹的模拟落点误差平均 0.74 mm、最大 1.69 mm。每条单独从停靠位开始 | [复现方法](sim_ros2/preview/pick_100/README.md) · [结果表](sim_ros2/preview/pick_100/index.csv) · [逐项检查](sim_ros2/preview/pick_100/checks.json) |
| 玩偶弹性 | 头部每侧行程 28 mm，腹部 15 mm，肩颈没有独立弹性关节。刚度、阻尼和抗扭摩擦仍含建模假设 | [实测约束与仿真假设](sim_ros2/preview/measured_pick_20261217/README.md) · [模型代码](sim_ros2/flat_toy.py) |

抓点按场景调过，俯趴时对接触参数尤其敏感。以上结果来自同一组场景上的调参与验收，不能据此推算真机成功率。仿真里手臂和夹爪同步 20 Hz，插值、物理和接触检查 240 Hz，渲染目标 60 Hz。详见[项目约定](AGENTS.md)。

**采集和部署的视觉输入分开。** 采集可用深度辅助定位与核验。最终真机 VLA 的视觉输入只用 RGB，裁剪、目标定位和动作修正均不能依赖深度。详见[采集与部署](calibration/c6_ros2/validation/nailong_20261217/README.md#采集与部署)。

## 控制、研究与历史资料

| 要查什么 | 入口与适用范围 |
|---|---|
| 真机底层接口与遥操 | [厂商 ROS 2 v1.3b](docs/CGXi_ROS2_v1.3b.md) · [右臂联调](calibration/c6_ros2/README.md) · [PICO 连续透传与计划回放](calibration/c6_ros2/PICO.md) · [取消及异常退出测试](calibration/ros2_check/README.md) |
| 仿真遥操效果 | [求解器对照](sim_ros2/preview/C6_RMPflow_PICO_AB.md) · [方向性阻尼](sim_ros2/preview/C6_manipulability.md)减少底座和腕部相互抵消的旋转。[J5 振动分析](sim_ros2/preview/C6_J5_jitter_research.md)区分输入和模拟驱动响应 |
| 双臂交接 | [任务与压缩模型](docs/毛绒玩偶交接.md) · [行为克隆](vla/README.md) · [ACT](act_experiment/README.md)。ACT 原有 4 个留出起点均完成，侧躺测试未抓起 |
| 其他训练资料 | [SmolVLA](act_experiment/sticker_smol/README.md) 的 100 条蓝色贴纸示范是另一个任务。[GR00T](gr00t_c6/README.md) 的既有数据早于 R43 几何更新 |
| 早期交接 | [12 月 12 日的 C6 与 Isaac Sim 报告](docs/C6_ROS2_IsaacSim_交接报告.md)保留早期联调结论和缺失原件的文件名。当前进展以上方实测记录为准 |
