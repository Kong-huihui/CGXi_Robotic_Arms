# 上行容量试验方法

实际载波为 n78 3350.82 MHz，名义信道 100 MHz，子载波间隔 30 kHz，初始 UL BWP 为 273 PRB，单层 CP-OFDM。另记录每轮实际 PUSCH 分配宽度及出现的 MCS。135 PRB 等试验限制属于调度资源，名义信道宽度与实际 PUSCH 宽度分别报告。[TS 38.104](https://www.etsi.org/deliver/etsi_ts/138100_138199/138104/18.06.00_60/ts_138104v180600p.pdf) [TS 38.214 §6.1](https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/16.17.00_60/ts_138214v161700p.pdf)

TDD 以 5 ms 为周期。原 SO101 配置含 5 个完整下行槽、1 个 6D/4 灵活/4U 特殊槽和 4 个完整上行槽。5 上行槽试验使用 4 个完整下行槽及相同特殊槽。6 上行槽试验使用 3 个完整下行槽和 10D/4 灵活/0U 特殊槽。灵活符号留作收发切换。每轮从 UE 的 RRC 接收记录核对组帧与 PUSCH TDA。K2 为调度 DCI 至 PUSCH 分配的时隙偏移。30 kHz 下 K2=4、6 分别对应 2、3 ms 的时隙间距。完整的准备时间按标准公式考虑调度符号、定时提前量和适用附加项。[TS 38.331 TDD-UL-DL-Pattern](https://www.etsi.org/deliver/etsi_ts/138300_138399/138331/18.08.00_60/ts_138331v180800p.pdf) [TS 38.214 §6.1.2.1、§6.4](https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/16.17.00_60/ts_138214v161700p.pdf)

使用标准 PUSCH MCS 表，自适应选择 QPSK、16QAM、64QAM。CRC、HARQ 重传、RLC 和现有安全协商保留。采用单小区、单 BWP、首符号监听，核对收到的 `SearchSpace` 和 `ControlResourceSet`。在 AL8 三候选试验中，保守候选上界 27，非重叠 CCE 上界 32，低于 30 kHz 单服务小区的 36/56 限制。基础 TDD 每 UE 每槽两条 UL DCI 的上限沿用当前实现。[TS 38.213 §10.1](https://www.etsi.org/deliver/etsi_ts/138200_138299/138213/18.05.00_60/ts_138213v180500p.pdf) [TR 38.822 FG 3-1](https://atisorg.s3.amazonaws.com/archive/3gpp-documents/Rel15/ATIS.3GPP.38.822.V1501.pdf)

OAI 通过重传比例的平滑估计选择上行 MCS。默认升阶与降阶门限分别为 0.05、0.15，升阶门限对照仅改为 0.11。门限是 OAI 调度策略参数。`--chest-time 1` 对照仅切换 gNB 对 PUSCH DMRS 的时域平均。频域位置对照采用同一 273 PRB BWP 内的调度掩码。基准与已核查的对照均从 UE 接收日志确认 RRC 选择了 128-NEA2 和 128-NIA2。[OAI MAC 参数说明](https://github.com/OPENAIRINTERFACE/openairinterface5g/blob/develop/doc/MAC/mac-usage.md) [TS 33.501](https://www.etsi.org/deliver/etsi_ts/133500_133599/133501/18.10.00_60/ts_133501v181000p.pdf)

试验接入门限是 gNB 拨测配置的原生 `prach_dtx_threshold`。将原 12 dB 改为 7 dB 的依据是接收端检测记录与 UE 实际生成的前导相符。保留原 PRACH 98、前导生成和 RAR/Msg3/Msg4。现平台固定数字 PRACH 幅度参考 128，缺少绝对功率标定和完整功率爬升验证。接入配对结果只支持本场地和短观察窗口，整机 EVM、ACLR、PRACH 检测率/误警率和正式一致性认证未测。[TS 38.211 §6.3.3](https://www.etsi.org/deliver/etsi_ts/138200_138299/138211/18.06.00_60/ts_138211v180600p.pdf) [TS 38.213 §7.4](https://www.etsi.org/deliver/etsi_ts/138200_138299/138213/18.05.00_60/ts_138213v180500p.pdf)

吞吐使用单流 TCP，默认每个测速连接选择 BBR，另一方向在独立窗口测量。核对经 `oaitun_ue1` 与 `ogstun` 的实际路由，以接收字节除以接收历时，保留启动后所有区间、零接收区间、重传和无线事件。UPF 使用进程、命名空间、套接字身份核验，在各轮统一增大接收缓冲并在结束后恢复。此试验未执行机器人动作。缺少完整窗口的失败只作为故障证据。

长测使用双端每 5 秒进程采样，核对 PID、启动时刻、启动 ID、可执行文件 SHA-256 与流量窗口覆盖。独立核验器交叉检查客户端和服务器套接字、会话标识、算法、未限速且无省略的单流参数、区间与接收总字节。严格一分钟吞吐下界按每秒移动的 60 秒窗口计算，仅累计完全位于窗口内的实收区间，另纳入结束对齐窗口。结果具有所测环境和时长的适用范围。

按 4D/5U、每 5 ms 五个完整 PUSCH 授权及一个混合短授权的理想情况，200 PRB、单层、标准表 0 的传输块速率如下。完整授权为 13 符号、三个 DMRS 符号，短授权为 3 符号、一个 DMRS 符号，实际抽样 TBS 与计算一致。容量模型计入每槽一次新数据授权，TCP、RLC、PDCP 和 HARQ 开销另计。[TS 38.214 §6.1.4.2、§5.1.3.2](https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/17.10.00_60/ts_138214v171000p.pdf)

| MCS | 仅完整槽 TBS 理论速率（Mbps） | 含混合槽 TBS 理论速率（Mbps） |
|---:|---:|---:|
| 14 | 59.43 | 62.04 |
| 17 | 71.69 | 74.76 |
| 20 | 92.20 | 96.19 |
| 22 | 108.55 | 113.27 |
| 24 | 125.02 | 130.44 |

200 PRB 未分核对照的实调中位 MCS 为 14，分核后的 15 分钟对照中位 MCS 为 18。保持相同的五个完整上行槽和一个混合短授权时，240／260／273 PRB 在 MCS 18 的理想 TBS 速率分别为 94.07／102.68／106.92 Mbps，在 MCS 19 分别为 104.80／113.27／119.69 Mbps。240 PRB 短测实收 76.20 Mbps。高资源配置仍取决于实际调度和译码结果，例如 260 PRB 实测持续回落到 MCS 0–3。表内速率用于解释时频预算，交付结果使用完整接收端计数。 [TS 38.214 §6.1.4.2、§5.1.3.2](https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/17.10.00_60/ts_138214v171000p.pdf)

## 复查基站接收指标

`compare_phy_quality.py` 根据两端原始试验目录生成 `phy-quality-comparison.json`。每个试验的 gNB 日志与现场核验导出的 SHA-256 一起校验。PHY 指标取每个帧相位保留的首次成功、满宽度 PUSCH，样本经过选择，适用于有限的诊断比较。PUSCH 能量／噪声比按 `(5 × ul_cqi − 640) / 10` 复算，`rssi` 保留代码值。MAC 的周期 SNR 统计含功率控制预计尚未反馈的分量以及平滑，目标附近的显示无法代替原始 PHY 指标。首传 CRC/DTX 按诊断的 `after5000` 边界聚合，与 TCP 计数时间范围分开。

## 再次启用容量试验

以下命令在本仓库的 Windows 工作目录执行，要求两端射频和机器人业务空闲，并复用本轮保存在两台主机私有目录的构建、原件和事务记录。每一步成功后再执行下一条。容量测试启动前仍会核对两端二进制、无线配置和助手的绑定。

```powershell
python -B -X utf8 uplink_capacity_20261123/tdd_extension.py reinstall --ue-launcher current
python -B -X utf8 uplink_capacity_20261123/guard_xer.py reinstall
python -B -X utf8 uplink_capacity_20261123/pusch_energy/remote_switch.py reinstall
python -B -X utf8 uplink_capacity_20261123/switch_hook.py install
python -u -B -X utf8 uplink_capacity_20261123/run.py ulcap_unique_case ul5-al8x3-prb200-bler11-ra70 --energy-candidate --split-gnb-workers --seconds 900
```

试验工具结束后会退出本轮射频进程。将两端恢复至试验前版时依次执行以下核验事务。若启用步骤失败，按其实际完成的事务状态核对恢复，保留原有私有备份。

```powershell
python -B -X utf8 uplink_capacity_20261123/pusch_energy/remote_switch.py restore
python -B -X utf8 uplink_capacity_20261123/switch_hook.py restore
python -B -X utf8 uplink_capacity_20261123/tdd_extension.py restore --ue-launcher current
python -B -X utf8 uplink_capacity_20261123/guard_xer.py restore
python -B -X utf8 uplink_capacity_20261123/verify_restoration.py
```
