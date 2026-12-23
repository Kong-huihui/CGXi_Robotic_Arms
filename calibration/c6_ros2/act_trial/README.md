# 右臂 ACT 单轮试跑

## 桌面控制台

在项目根目录双击 [ACT右臂控制台](../../../ACT右臂控制台)。已启动的窗口会被唤回。唤回接口不接收控制指令。打开窗口只检查启动环境、读取会话和历史画面。未运行时标有“上一轮末帧”的照片和数值均为历史记录。

此工位普通桌面服务直接启动 `bwrap` 曾出现 [uid map 权限错误](../../../.isaacsim-local/check/act40.fzcpkd4n/read.log)，故障发生在首次读取设备前。请在已支持 `bwrap` 的项目会话中用下列命令启动本次登录的控制台。使用 `--scope` 保留发起进程的环境，单独使用 `systemd-run --user` 启动服务无法保留该环境。控制台会先用空命令验证设备模式和断网模式，失败不会连接设备。

```bash
systemd-run --user --scope --collect --unit=cgxi-act-panel -- /usr/bin/python3 -E -s -B calibration/c6_ros2/act_trial/panel.py --resident
```

此模式下空闲时点关闭会隐藏窗口并暂停界面轮询，不持有控制柜或相机连接。双击根目录图标可再次显示同一窗口。空闲时 Ctrl+Q 会退出控制台。完全退出或注销后，若桌面权限仍不支持 `bwrap`，需从支持它的会话重新启动。未修改系统安全配置。

1. 现场沿用 C6 工位值守和控制柜保护。执行前右臂回到训练起点，夹爪空载全开，人员撤出工作区并值守急停。
2. 面板只提供 ACT 时序集成。可先点“只读检查起点”，检查结束不会运动。选“真机执行一轮”会重新检查，通过后直接执行。每次仅运行一轮，不自动回位。
3. 正常放置并撤离后点“空爪回位”。这会单独启动一次右臂回位，自动完成规划、验证和执行。结束后等待你手动启动下一轮 ACT。
4. “请求停止”只向当前独立任务写入停止请求。等待回读结果。软件请求可能受通信延迟影响，不能代替独立急停。任务运行时关闭窗口会最小化，独立进程仍在运行。可从“运行目录”查看日志。

启动器可在项目根目录用 `gcc -pipe -O2 -Wall -Wextra calibration/c6_ros2/act_trial/launcher.c -o ACT右臂控制台` 重建。

## ACT 时序集成和终止头

第 109 轮模型使用 [LeRobot 的 ACTTemporalEnsembler](https://github.com/huggingface/lerobot/blob/main/src/lerobot/policies/act/modeling_act.py)。每个新动作以当前两路 RGB、实测关节和开度做一次前向计算，输出未来 40 步。沿用权重配置 `temporal_ensemble_coeff=0.01` 和 `n_action_steps=1`，直接调用 `policy.temporal_ensembler.update`，按动作时刻对齐最多 40 次预测。预热、只读检查、实际执行各自重置集成历史。未重新训练 ACT。

发送周期目标 50 ms。收到前一条指令的应答后，开始下一轮反馈和推理，发送时按上次实际下发时间计时。上个动作若因夹爪独占写入或总线反馈延后，会沿用该步预测，直到对应的手臂指令收到应答才推进。一次执行里不重复请求同一动作。原有总线、时效、速率和运动检查继续生效。

终止头与 ACT 共享解码特征，逐步计算剩余步数。首次估计进入最后 20 步就记录预计终点，直到该点仍逐步推理。预测超出 1000 步时保留上限。任务日志 `request.json` 记录 `profile=act_temporal_109` 和 `step_limit=1000`。到达预计终点或上限时，`move/trace.jsonl` 的 `end_reason` 分别为 `learned` 或 `limit`。

终止头用 27 条示范训练 60 轮，留出第 15、17、24 条。模型和[训练记录](../../../act_experiment/c6_real/continuous109)保存在项目中。原始示范长度为 816–853 步，其中 5 条长于 840 步。

## 空爪回位

适用于白纸上方放置并撤离后的空爪，沿用工位模型和已标定的起点。相机提供监看画面，回位不加载 ACT，也不从画面重建障碍物。仿真中玩偶位于白纸中心。未确认停稳、空爪到位或当前位置不在适用范围时，不发回位轨迹。若已经在起点且全开，只做回读。

每次从现场重新测量。必要时先在原地张开空爪至标定的 145 mm，再独立回读。按实测关节角求解，保持松爪姿态先抬升至至少 944 mm，横移到起点上方，再调姿到训练起点。Isaac Sim 以 240 Hz 检查 240 个 20 Hz 动作点和 12 个保持周期，随后进行模拟柜回放。执行前再核对实测起点与计划。执行后独立回读关节、开度和队列。回位进度仅计 240 个动作点，独立于 ACT 步数。

## 命令行

从项目根目录运行 `python3 -B calibration/c6_ros2/act_trial/run.py 模式`。启动命令打印本轮目录后退出。机器上的用户级 systemd 在独立的 `cgxi-c6-act.scope` 中管理这一轮进程。没有控制终端，不依赖 Codex 持续在线。同一时间只能运行一轮。退出登录、关机或系统发出的终止信号仍会影响任务。

| 模式 | 行为 |
| --- | --- |
| `offline --replay JOB` | 使用历史到位后迟报接触的任务目录，断网回放反馈并模拟首段。 |
| `park-offline --replay JOB` | 使用历史 `status/state.json` 模拟张爪、Isaac Sim 验证与模拟柜全程回放。不会连接真机。 |
| `park` | 单独启动真机空爪回位。只用当次测量，完成后不启动 ACT。 |
| `replay --episode DIR` | 在隔离网络里按 20 Hz 逐帧使用本机双路录像和对应实测状态做时序集成，到预测终点、录像末尾或步数上限结束。无设备连接。 |
| `observe` | 从静止位置只读采样 8 帧，用当前开度和双路 RGB 预测 40 步，记录后退出。 |
| `check` | 并行启动双相机、预加载本地 ACT、只读测量起点。起点通过后用新观测核验首段预测，无动作。 |
| `move` | 真机单轮。要求右臂已在训练起点、夹爪全开。完成同样的检查后即执行。结束或异常后独立读回，不自动续跑或回位。 |
| `status` | 查询当前会话或最近一轮的进程和结果。 |
| `stop` | 核对当前会话 ID 后写入停止请求。请求发出后用 `status` 核对退出结果。 |

每轮使用独立的 `.isaacsim-local/check/act40.*` 目录。`request.json` 是启动请求，`owner.json` 记录独立任务的 PID 和 systemd 会话 ID。`service.log` 保存入口输出，`result.json` 保存结束原因。启动返回只表示会话已建立。任务结束后进程组自动释放，没有常驻的运动控制进程。现场软件停止请求文件为本轮目录中的 `stop.request`。控制柜的急停和既有保护保持有效。

可用下面的命令执行无动作的测试与查询。

```bash
python3 -B calibration/c6_ros2/act_trial/run.py offline --replay .isaacsim-local/check/act109chunk40.3Ou4OW3B
python3 -B calibration/c6_ros2/act_trial/run.py park-offline --replay .isaacsim-local/check/act40.h5ttn83b
python3 -B calibration/c6_ros2/act_trial/run.py status
```

## 预测与执行

加载本机第 109 轮权重。输入为双路 RGB、六轴角和开度。模型每步预测，实际耗时受夹爪写入、设备反馈和计算延迟影响。原始窗口和集成输出分别为 `reply.actions` 和 `reply.action`，见 `move/queries.jsonl`，下发与回读见 `move/trace.jsonl`。按 `progress` 对齐动作索引，只将 `kind=jaw` 计作夹爪写入。

没有白纸坐标、抓取阶段、自动补夹或手工轨迹。夹爪接触后维持夹持，不再次施压。松爪由 ACT 的开度请求决定。保留设备开度范围、寄存器到位容差、关节和运动保护、通信及图像时效检查。

AG-105 闭爪到位后，若两次总线扫描周期内由状态 1 转为 2，且指令、上一实测和本次实测寄存器完全相同，则记录 `late_contact`，不重发闭爪。重复到位读数不会延长窗口。仅用于本流程。

夹爪状态码由驱动读取，模型只接收实测开度。状态变化，不会触发任务层停机、补夹或额外预测。状态 `3`、状态 `2` 到 `1` 和状态 `2` 的重新出现均由驱动记录。运动结束后，`status.py` 只读核对机械臂已经静止、队列为空和总线反馈一致。关节限制、控制柜模式、通信、图像时效和指令速率校验仍然生效。`sequence_complete` 只说明 ACT 指令序列完成，抓放结果需要另行核验。

## 夹持中断复盘

双路相机各在内存暂存最近 36 帧 RGB，约 10 Hz。若 `move/fault.json` 记录状态 3、未指令松爪却丢失夹持或意外接触，两个相机线程正常退出后才在本轮目录写入 `grip_review/`。仅保留故障前 2.5 秒至后 0.5 秒内可用的本机画面。正常运行不保存这段历史。相机进程异常退出时可能没有画面。诊断不参与动作选择、补夹或停机。

以首次触发中断的夹爪回读结束时间为零点，按 `frames.csv` 的曝光相对时间对照 `timeline.csv`。后者依次记录反馈时间、状态、实测位置、目标回显、ACT 预测目标、实际夹爪写入、写入时间和中断原因。开度列为 AG-105 寄存器值，空白表示本周期没有对应记录。未写入的预测不能作为松爪证据。若先报 1、停稳后才报 3，可再核对 `status/state.json`。两路画面分别按时间戳对齐，不能仅凭玩偶仍在指间推断夹持力。

## 2026 年 12 月 19 日验证

在本机用两路录像重新推理，逐步核验 LeRobot 输出与独立加权计算相符。[时序集成结果](../../../act_experiment/c6_real/continuous109/temporal_eval.json)与[旧拼接方式历史结果](../../../act_experiment/c6_real/continuous109/overlap_eval_1000.json)按相同的留出示范和共同区间比较。指标是六轴关节目标二阶差分均方根，单位为度。推理耗时为去掉前 32 步后的模型计算中位数，不含图像读取和控制柜通信。

| 留出示范 | 示范长度 | 预计终点 | 旧拼接 | 时序集成 | 降幅 | 推理中位数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [15](../../../.isaacsim-local/check/act40.x4macq0a/replay_report.json) | 829 | 828 | 0.0591 | 0.0189 | 68.0% | 5.42 ms |
| [17](../../../.isaacsim-local/check/act40.je6e3ftd/replay_report.json) | 823 | 824 | 0.0380 | 0.0192 | 49.6% | 5.44 ms |
| [24](../../../.isaacsim-local/check/act40.z_eg7qbr/replay_report.json) | 846 | 848 | 0.0415 | 0.0212 | 49.0% | 5.42 ms |

用 `python3 -B calibration/c6_ros2/act_trial/eval_temporal.py .isaacsim-local/check/act1000.jLED92kc` 后接以上三个回放目录复核。录像结束后不生成新观测。另将上述预测送入[断网模拟柜](../../../.isaacsim-local/check/actNative.ulDLnICX/full.py)，第 17、24 条在模拟柜末尾额外保持最后输出 1、2 步，仅检查执行流程。三条均通过。模型输出更平滑，真机闭环表现仍待实测。[反馈测试](../../../.isaacsim-local/check/act40.be6fwkga/test.log)和[现场只读检查](../../../.isaacsim-local/check/act40.dpnx97jd/check.log)均通过。

## 历史运行记录

控制台的空爪回位已有[第一次](../../../.isaacsim-local/check/act40.lbz1x9zq/result.json)和[第二次](../../../.isaacsim-local/check/act40.n3kxku5b/result.json)真机回位记录。离线测试另有五条。使用[末态一](../../../.isaacsim-local/check/act40.88z2_leo/return.json)和[末态二](../../../.isaacsim-local/check/act40.yqro7kf9/return.json)的历史实测关节角模拟空爪全开，再用旧版第 [15](../../../.isaacsim-local/check/act40.m4wyujj9/return.json)、[17](../../../.isaacsim-local/check/act40.9a9ws_nf/return.json)、[24](../../../.isaacsim-local/check/act40.wsaa3csn/return.json) 条的模拟柜末态单独规划。五次均完成 3024 个物理步和模拟柜回放，未检测到玩偶接触。模拟全开和模拟柜回放不属于真机回读。

已验证启动进程退出后[独立会话](../../../.isaacsim-local/check/act40.cjcb7yrl/session.jsonl)完成了[双视角录像 840 步预测](../../../.isaacsim-local/check/act40.cjcb7yrl/replay_report.json)。[手动停止测试](../../../.isaacsim-local/check/act40.t6lqe_0a/result.json)使用另一条录像。[只读测量](../../../.isaacsim-local/check/act40.2zkubge3/measurement.json)与[双相机预览](../../../.isaacsim-local/check/act40.2zkubge3/preview.json)来自现场。[断网测试](../../../.isaacsim-local/check/act40.403msbc0/test.log)覆盖迟报夹持、疑似滑脱和停稳核验失败。

移除旧模式前的[真机运行](../../../.isaacsim-local/check/act40.b11_i3ca/move.log)完成 632 个动作后触发本机 `joint rate` 检查。最后一次记录的目标与实测差距在第 1、5 轴上为 8.32° 和 8.19°。下一目标相对上一目标最大变化 2.69°。旧版未记下拒绝当帧的实测角，不能用上一帧代替。控制进程发出 STOP，随后[独立回读](../../../.isaacsim-local/check/act40.b11_i3ca/status.log)确认停稳、队列空、夹爪仍报夹持。

## 启动优化和退出诊断

每轮 ACT 启动时并行初始化两路只读连接、相机和 GPU。预热只使用零张量，随即清空集成历史。两路连接互相核对，保存 8 帧静止反馈至 `check/feedback.jsonl`。起点确认后才发布 `ipc/snapshot.ready`，使用当轮图像和实测状态预测。第 9 帧用于检查首个 40 步窗口及各相邻段。控制台的“只读检查起点”到这里就结束，连接随会话关闭。

点击“真机执行一轮”会在同一次会话里完成上述检查。同一轮复用连接和 ROS 序号，不跨轮复用设备状态。启动时核验 `verified`，只读检查通过后由主进程生成 `launch.verified`，控制进程核验两份清单后再次读取控制柜配置、关节和开度。正式执行时重置模型历史，按新反馈和 RGB 预测。退出后仍单独连接并读取停稳状态。模拟柜保留在 `offline` 和独立空爪回位中。

按 `request.json` 写入至检查日志最后一次写入的时间比较，改动前两次独立只读检查为 [10.28](../../../.isaacsim-local/check/act40.dpnx97jd/check.log) 和 [10.20](../../../.isaacsim-local/check/act40.thfjf475/check.log) 秒。改动后三次为 [3.56](../../../.isaacsim-local/check/act40.lhvw7q4z/check.log)、[3.69](../../../.isaacsim-local/check/act40.iakla51g/check.log)、[3.51](../../../.isaacsim-local/check/act40.zvez6xdi/check.log) 秒。计入进程退出后分别为 4.94、4.96、4.26 秒。三次均未发运动或夹爪指令。正式执行分支的连接交接和首个动作已用[断网模拟柜](../../../.isaacsim-local/check/act40.i2p4i_j0/test.log)验证。真机从启动到首个动作的耗时待实测。

单点关节变化检查同时比较新目标和当帧实测、上一目标。若其中一项超出单周期允许变化，`move/fault.json` 会记录对应的 `reference`、关节编号、实测帧、目标和限值。被拒绝的点未下发。该检查不能直接证明电机实际超速。

`session.jsonl` 记录各进程的 PID 和退出码。沿用项目的 `signal_info.c`，主会话、相机、模型和运动进程分别写入 `*.signal`。信号记录的 `sender` 是内核提供的发送 PID。进程名是辅助信息。会话若没来得及汇总，可使用项目的 `sigrec.records` 读取原始文件。退出码 143 本身无法证明发送者。不要复用或自动接续已停止的真机任务。
