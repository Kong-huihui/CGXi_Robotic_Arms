# Fast-RUA C6 蓝下黄上成功版

2026 年 12 月 22 日 18:29，真机任务 `3bp8um83` 完成。指令为“在灰盒中央堆叠，蓝下黄上。”两次 `robot.place_block` 都返回 `placed`，停稳和开爪前的承重复核均为 `persistent_change`。末次回读为空爪，指尖高度 984.43 mm，开度 101.44 mm。模型收到任务至报告完成约 89.3 秒。

[双视角录像，93 秒](records/stack/dual-rgb.mp4) · [撤离后画面](records/stack/final.png) · [模型调用与反馈](records/stack/agent-events.jsonl) · [控制器记录](records/stack/session/)

| 放置步骤 | 控制调用 | 慢探起点 mm | 预计落座 mm | 最深规划点 mm | 实际停稳 mm |
|---|---|---:|---:|---:|---:|
| 蓝块入灰盒 | 0008 | 839.13 | 839.13 | 834.53 | 836.48 |
| 黄块叠到蓝块上 | 0021 | 921.27 | 919.07 | 914.47 | 917.76 |

表中均为该次抓取的指尖高度。底块与上块的位置、方向及抓取偏移来自当次观测。真机记录供复盘使用。新场景需要重新观测和规划。

## 版本内容

- `fast-rua-c6.tar.gz` 保存当前项目内 400 个文件，包括控制台及启动器、C6 适配、视觉、技能、测力与轨迹程序、标定、Fast-RUA harness 源码、测试和本机推理启动脚本。按工作区文件归档，包含尚未提交的修改。
- 方块技能为 `cube_vertical_force`，预开 70%，pitch 90°，roll 0°，按方块边缘调整 yaw。按 20 Hz 下发，远段最高 80 mm/s，接近段降到 10 mm/s 以内，慢探段最高 2 mm/s。电脑端测力沿用阈值 2.5（设备原生单位）。承重确认后分段松到 102 mm，撤离后恢复预开。
- 灰盒内已确认承重的底块，在同一任务内重新识别后按盒底高度加 80 mm 复核支撑高度。视觉读数较高时提前进入慢探。下放起点与空爪撤离高度独立。
- 本轮进程于 18:27:54 启动，18:27:56 更新了两条异常提示，分别用于持物重启和误传 `measure(box=...)`。该轮没有触发这两个分支。归档保留当前提示，另按编辑记录重建了启动时措辞的 [差异补丁](at-launch.patch)。测试补充了模拟相机时间戳。抓放、测力和控制参数未变。
- `records/stack` 保存该轮双路 RGB、时间戳、工具事件和 29 组控制请求及回读。另在 `records/manual` 保留独立会话 `t63pevc4` 的测力续放记录与四张双视角画面。该次人工接手从 928.78 mm 下降至 916.80 mm，确认承重后分段松爪，空爪抬至 979.97 mm。
- 归档时离线测试通过 166 项，包括 163 项业务测试和 3 项语音界面测试。模型权重、Python 环境、Isaac Sim、外部 SDK、控制柜参数和远端服务未打包。真机记录只保存在本机，已从本目录的 Git 跟踪范围排除。

## 解包与核验

在原项目根目录执行。解包到新的临时目录，保留现有工作区，不启动真机程序。

```bash
set -e
backup="$PWD/versions/fast-rua-blue-yellow-20261222-1829"
(cd "$backup" && sha256sum --quiet -c archive.sha256)
copy=$(mktemp -d "$PWD/.isaacsim-local/check/blue-yellow.XXXXXXXX")
tar -xzf "$backup/fast-rua-c6.tar.gz" -C "$copy"
(cd "$copy" && sha256sum --quiet -c "$backup/SHA256SUMS")
printf '%s\n' "$copy"
```

如需对照成功轮启动时的两条异常提示，在上面解包出的副本中执行 `(cd "$copy" && patch -p1 < "$backup/at-launch.patch")`。补丁只改提示文字。恢复当前提示可在同一副本中反向应用补丁。
