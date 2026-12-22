# 商用 5G 模组接入与上行实测

2026-12-19 晚，L20 经 USB 连接移远 RM500U-CNV，在约 1 米室内空口接入自有 OAI gNB 和 Open5GS。新卡发卡和 SUCI 配置见 [首次接入](air-attach.md)。测试端点为 L20 和同机部署在基站主机上的 UPF 隧道地址。只统计应用载荷，Mbps 按每秒 10⁶ 比特计。

## 测试方法

- 固定 n78、100 MHz、30 kHz、273 PRB、5 个完整下行时隙、1 个混合时隙、4 个完整上行时隙。仍用原配置的 135 PRB 连续上行区间与单层传输，保留功率余量检查、HARQ、RLC、链路自适应和加密。RRC 日志中 ciphering 和 integrity 算法编号均为 2。默认承载为 internet、5QI 9，无业务优先调度。未使用原 UE 的 USRP。
- 观察核心网注册、RRC 重配、PDU 会话及 UPF 地址。L20 绑定 USB 网卡地址，与 UPF 之间只使用专门路由，保留有线 SSH。核对 ogstun 的 ICMP 报文、测速对端地址及独立网卡字节增量。两个方向单独顺序测量。
- iperf3 3.9，单 TCP 流，默认拥塞控制，除另注外 2 秒预热再计时 15 秒。上行为 L20 客户端向 UPF 发送，下行加 `-R`。取接收端实收字节除以接收端实际时长。有些轮次末尾出现约 10 秒等待，完整统计保留这段时间。没有拿发送端的报价替代接收值。
- [固定长度 TCP 交叉核验](tcp_air_probe.py) 每次创建新连接，直接传未压缩的二进制测试数据。用同一随机 64 KiB 数据块填充，无存盘，接收端核对完整 SHA-256 并回复。计时覆盖 L20 建连至确认，包含传输和哈希开销。测试范围不含相机编码、推理或 ROS。报告中的 32 MiB 等于 33,554,432 字节。
- [脱敏试验数据](air-results.json) 保留各次方向、时长和接口累积字节差。接口差值含协议开销和预热，不作为业务吞吐。UDP 的计量按接收端区间字节相加，未使用发送目标速率。

## 逐项对照

RNDIS 路由模式下测试流发生上行中断，CID 2 改为 IPv4 仍不能正常发送同一 UDP 流。保留 CID 2 自动拨号，切到网卡直通后，主机可以使用核心网授予的 IPv4 地址。默认网关不切换。外盒只接原 USB 线，不需要回接故障 UE 射频盒。USB 网卡模式参照[移远网卡拨号应用指导第 3 章](https://forumschinese.quectel.com/uploads/short-url/hjQujbZ7yLjKCdSOWBuk7p0QP4Y.pdf#page=13)。

| 运行及数据前缀 | 控制参数 | 测量情况 |
| --- | --- | --- |
| l20_1219_attach01，d_ | 30 dB，最小收发间隔 8，RNDIS 直通 | TCP 上行接收 1.13、1.09 Mbps，下行 4.14、5.25、4.44 Mbps。上行 3 Mbps UDP 发送 12 秒，在接收端历时 32.62 秒，平均仅 1.10 Mbps。另有一次 TCP 输出无法解析，未列入数值 |
| l20_1219_target17，s17_ 和 file17_ | 17 dB，间隔 8，RNDIS 直通 | TCP 上行实收 12.77、12.76、21.05 Mbps，前两轮接收计时异常延长。32 MiB 上传三轮 20.89、21.04、21.04 Mbps。下行 TCP 中位 3.05 Mbps |
| l20_1219_target17_k6，k6_ 和 file6_ | 17 dB，间隔 6，RNDIS 直通 | 32 MiB 上传三轮 33.52、33.02、27.34 Mbps。下行时主机 rx_frame_errors 持续增加，基站当时的 dlsch_errors 为 0 |

原 30 dB 目标下，日志显示归一化 PH 约 12 dB，满载上行 NPRB 约 8。调低目标后，PH 可达约 24 dB，分配可达 135 PRB。基站的 nr_ul_check_phr 仍按上报余量限制授权。各次 run.conf 对照只改了指定一项。最小间隔是 OAI 的 min_rxtxtime，不代表所有授权的实际 K2 均相同。

| 目标与时隙 | run.conf SHA-256 |
| --- | --- |
| 30 dB，8 | `7482ebc486959f0b9857c65d0a0ed3b2eaf1406fbd4008102a8e953c1d4238bb` |
| 17 dB，8 | `22b9cf9398368e7c65d493af366d1597683192d984494fd68e305b9b2a5f65ea` |
| 17 dB，6 | `431080685250860e52246843f9701c72acd250692cf32c1004f1520c26c729b9` |

## 最终 USB 与空口配置

最后一组仍用 l20_1219_target17_k6 的 17 dB、6 个时隙配置。RNDIS 接口累计 5,344 次接收帧错误，下行三轮 4.56、4.11、3.84 Mbps。换用移远支持的 Linux ECM，保留直通模式，重启模块后重新取址，复用同一基站进程。再次通过核心网和 ogstun 交叉核验。对照包含模块重启和重新接入，截至 23:24:30，ECM 的 rx_frame_errors、rx_errors、tx_errors 均为 0。单次对照无法确定具体固件缺陷。

| 测试 | 应用实测 |
| --- | --- |
| ECM 单流 TCP 下行三轮 | 95.57、84.60、97.19 Mbps，中位 95.57 Mbps |
| ECM 单流 TCP 上行三轮 | 16.39、16.13、26.78 Mbps，中位 16.39 Mbps。各轮发送端目标 15 秒，接收端分别记录 25.72、25.61、15.90 秒，均为零 TCP 重传 |
| ECM 32 MiB 上传 | 31.64、30.64、32.00 Mbps，中位 31.64 Mbps。三次校验均通过 |
| ECM 8 MiB 下载 | 69.17 Mbps，通过内容校验 |
| ECM TCP 单流上行 60 秒，无预热 | 接收端记录 71.072 秒，223,620,064 字节，25.17 Mbps，TCP 重传 0。包含最后 10.01 秒仅收到 11,232 字节的尾段 |
| ECM 256 MiB 连续上传 | 81.249 秒，26.43 Mbps，两端核对 268,435,456 字节正确 |
| ECM 20 Mbps 上行 UDP | 数据报 1,200 字节，发送 25 秒，核对接收端各区间共 62,498,400 字节，按 25.055 秒计为 19.96 Mbps。丢包 0/52,082，接收端抖动约 0.60 ms |

[20 Mbps 上行时](ping-udp20.json)与[无测速负载时](ping-idle.json)分别通过 USB 接口向 UPF 发送 100 次 ICMP，间隔 200 ms，全部返回。上行负载下平均 RTT 15.46 ms，P95 为 20.8 ms，最大 22.3 ms。空闲对照平均 14.90 ms，P95 为 18.7 ms。P95 取从小到大第 95 个结果。这些统计不包含刚建立会话时的首包延迟，ECM 刚完成配置时第一个 ICMP 的 RTT 约 795 ms。探测 RTT 不能替代端到端图像时延。

机器人图像可以先用 15–20 Mbps 总编码码率试运行，为突发帧和其他流量留出空间。实测依据是 20 Mbps 连续 UDP 和 256 MiB TCP。尚未实测相机、编码器、控制环路并发。不要把负载测试中的短时零丢包外推为持续保障。

## 适用范围

- 初始上电时存在注册后短暂失步，随后能自行重接。两次调整基站配置后，模块在保留本次数据地址的情况下再次连通。更换到 ECM 后第二轮下行中，23:19:11 核心网记录了 Service Request 和旧上下文释放，基站重新建立承载。该轮出现约两秒速度下滑，TCP 连接继续传输，整轮保留。未证明任意断线后都能自动恢复。
- 默认数据业务可用，IMS 语音未签约。新卡采用 SUCI Profile B，身份保护、接入层加密与信令完整性均已启用。默认路由指示的日志告警见首次入网记录。只对上述单终端现场条件负责。没有做多终端、移动性、长期稳定性或完整 3GPP 一致性认证。不能把一个文件的最高速度当作可保证的机器人业务速率。
- 该次业务 IP 动态分配，USB 重连后不要写死旧设备名或 IP。当前默认校园路由未修改。机器人后续若访问其他服务器地址，需单独核对实际经过的路径。

## 复现实验

1. 先核实实验室发射条件与基站可用性。若已有 nr-softmodem 在运行，不再启动第二份。原脚本保持默认行为，商用模组用下列额外参数，根目录为实验仓库。使用新的运行名以隔离日志。

```bash
case_id="l20_cots_$(date +%Y%m%d_%H%M%S)"
sudo python3 scripts/radio_session.py gnb "$case_id" --seconds 1800 \
  --security nea2 --driver rebuilt --rf-plan n78-100mhz-inband-20261114 \
  --packet-lead 64 --tx-backoff 26 --dl-min-mcs 0 --dl-max-mcs 17 \
  --so101-ul-mcs-range --so101-control-al4 --so101-idle-frame --so101-two-al8 \
  --ul-lower-band-only --gnb-ul-outcome-diag --gnb-rx-digital-shift 3 \
  --tdd-profile dl5ul4 --pdcp-reordering-ms 100 --min-rxtxtime 6 \
  --burst-tx --mac-rate-diag --harq-link-diag --harq-link-stride 31 \
  --dpdk-haswell --rx-burst-limit 64 --verify-gnb-rx-burst --siso-copy-mode both \
  --gnb-rlc-poll-stage rlc-poll-highest-v2-ul-dci-budget01 --gnb-rlc-poll-highest \
  --force-dl-64qam --force-ul-64qam --cots-pusch-snr-x10 170
```

2. 模组沿用本次的 n78、NR5G-SA、自动选网、CID 2 侧 IPv4 internet、自动拨号、usbnet 1 与 nat 0。确认 AT+C5GREG? 已注册，AT+QNETDEVSTATUS=2 所报地址与 SMF 的 IPv4 对应。USB 插拔后，接口名和动态地址可能都变化。读取 AT 命令前应避免与 ModemManager 抢占串口。
3. L20 的 5G 地址和 /32 路由仅在网卡本次连接期间有效。先通过 lsusb -t 和 sysfs 确认移远的 cdc_ether 接口。若 DHCP 已正确配置对应地址和到 UPF 的路由，则跳过手动加地址。无地址且确认本次会话已建立时，下面两变量必须以当次回读为准。保留校园管理口和默认路由。

```bash
# dev 为核实后的 USB 接口，ue 为本次会话的 IPv4
: "${dev:?USB interface}" "${ue:?PDU IPv4}"
sudo ip link set dev "$dev" up
sudo ip -4 addr add "$ue/32" dev "$dev"
sudo ip -4 route add 10.45.0.1/32 scope link dev "$dev" src "$ue"
ip -4 route get 10.45.0.1
ping -I "$ue" -c 6 10.45.0.1
```

4. UPF 主机运行 `iperf3 -s -B 10.45.0.1 -p 5293 -1 -J`，L20 运行 `iperf3 -c 10.45.0.1 -B "$ue" -p 5293 -P 1 -t 15 -O 2 -J`。下行时重新启动一次性服务端，客户端加 `-R`。本次 L20 使用了临时目录中与基站相同版本的 iperf3 及依赖，并未更改系统安装。
5. 固定文件大小测试在 UPF 主机运行 `python3 tcp_air_probe.py upf UL "$ue" --mib 32`，再在 L20 运行 `python3 tcp_air_probe.py ue UL "$ue" --mib 32`，两侧的 ue 变量相同。只连接指定私网端点，监听一个连接，传输后退出。测试脚本只校验传输内容，不对端点做身份认证。应用实测时同时查看 ogstun 与 USB 字节增量。
