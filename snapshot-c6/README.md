# C6 与 Fast-RUA 代码备份

2026 年 12 月 23 日，分支 `codex/backup-c6-fast-rua-20261223-1407`。基于工作区当时的 main 和未提交文件生成。源文件、可执行权限及工位依赖按项目目录保存。备份包括以下入口。

| 内容 | 路径 |
| --- | --- |
| 双相机控制台和运行框架 | [控制台](../fast_rua_c6/console.py) · [任务适配](../fast_rua_c6/general_task.py) · [Fast-RUA 运行源码](../.isaacsim-local/fast-rua/upstream/harness/) |
| Skill | [方块抓放](../fast_rua_c6/skills/cube_vertical_force.md) · [工位协作](../.agents/skills/cgxi-c6/SKILL.md) · [框架技能](../.isaacsim-local/fast-rua/upstream/harness/skills/) |
| 运动与测力 | [真机执行](../fast_rua_c6/primitive.py) · [下放曲线](../fast_rua_c6/placement_motion.py) · [测力](../fast_rua_c6/force_watch.py) · [关节与夹爪控制](../calibration/c6_ros2/) · [运动学](../sim_ros2/pico_motion.py) |
| 视觉与工位 | [腕部标定](../sim_ros2/preview/soft_side_pick/wrist-check.json) · [场景](../sim_ros2/flat_d455.usda) · [方块跟踪](../fast_rua_c6/cube_tracker.py) |
| 说明和测试 | [演示框架](../Fast-RUA真机演示框架.md) · [运行说明](../fast_rua_c6/README.md) |

本版沿用 70% 预开度和 20 Hz 控制周期。方块入盒时若没有有效盒底高度，程序使用盒沿高度安排慢探，以本次闭爪后指尖相对桌面的高度换算下界，持续承重确认后分段松爪。备份时新逻辑已通过本地离线测试和蓝块测力记录回放，未做接入后的整轮真机验证。

## 还原与校验

在单独的空目录克隆，避免覆盖已有工位文件。以下命令只下载和校验代码。

```sh
git clone --single-branch --branch codex/backup-c6-fast-rua-20261223-1407 https://github.com/Kong-huihui/CGXi_Robotic_Arms.git CGXi-C6-snapshot
cd CGXi-C6-snapshot
sha256sum --quiet -c snapshot-c6/SHA256SUMS
```

清单覆盖 1343 个普通文件。两个符号链接由 Git 保存，仿真目录的 out 链接采用项目内相对路径。保留隐藏目录。框架源码已包含工位修改，恢复此版本时不必重复应用补丁。

本备份不含真机原始图像、录像、轨迹数据集、权重、推理密钥、旧版本目录、仿真渲染缓存和本机运行环境。厂商 ROS 2 v1.3b 分发包内有现场连接配置，需在工位单独恢复到原路径。设备侧参数和远程服务器环境由现场单独管理。可参阅 [SDK 动态库校验清单](sdk-libraries.sha256)、[Python 版本记录](python-versions.txt) 和项目运行说明。恢复到其他机器时须核对路径、设备连接配置及标定。
