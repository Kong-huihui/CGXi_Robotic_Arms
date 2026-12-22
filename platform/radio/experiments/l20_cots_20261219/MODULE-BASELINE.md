# 商用 5G 模块联调基线 · 2026-12-19

本版本专用于自有 OAI 基站、Open5GS 和商用 5G 模块之间的连接、测速及机器人图像上行联调。UE 由带实验 USIM 的移远 RM500U-CNV 承担，未使用 UE 侧 USRP 和 nr-uesoftmodem。原双 USRP 实验记录另行保留。

Git 标签为 `baseline/cots-5g-module-20261219`。实测数据提交为 `9b89b9d`。标签增加了用途说明与换机步骤，保留该次实验的启动代码与数据。

## 经实机验证的组合

| 位置 | 条件 |
| --- | --- |
| 基站和核心网 | Pro6000、OAI、Open5GS，PLMN 001-01，n78 SA，100 MHz，30 kHz，273 PRB，DL5/UL4 加混合时隙 |
| 调度 | 上行 135 个连续 PRB，PUSCH 目标 17 dB，min_rxtxtime 6，保留功率余量与重传检查 |
| 终端 | 领航创智 LH6GMZ01，移远 RM500U-CNV，实验 USIM，现场约 1 m，四根天线 |
| 模块 | NR5G-SA、n78、CID 2 自动拨号，IPv4、internet、USB ECM（usbnet 1）、直通（nat 0） |
| 已测主机 | L20，Ubuntu 22.04.5 LTS，内核 6.8.0-138-generic，cdc_ether 驱动，USB 协商 5000 Mbit/s |
| 数据路径 | L20 通过 USB 访问 UPF 10.45.0.1，专用主机路由。原有有线网络承担 SSH 管理 |

## 实测结果

| 项目 | 结果 |
| --- | --- |
| 256 MiB TCP 上传 | 完整校验通过，81.25 秒，26.43 Mbps |
| 32 MiB TCP 上传 | 三次均校验通过，中位数 31.64 Mbps |
| iperf3 单流 TCP 上行 | 设定 60 秒，接收端含尾段等待实计 71.07 秒，25.17 Mbps。另三次 15 秒短测中位数 16.39 Mbps，详见报告 |
| iperf3 单流 TCP 下行 | 三轮中位数 95.57 Mbps，最低 84.60 Mbps |
| UDP 上行负载 | 目标 20 Mbps，实收 19.96 Mbps，25 秒内未观察到丢包。同期 100 次 ICMP 往返 P95 为 20.8 ms |

建议从 15–20 Mbps 的图像总编码码率开始应用联调。现场有过初始失步、上下文重建与短测计时拖尾。该记录仅覆盖单终端室内测试，不提供持续带宽保证或 3GPP 一致性认证。

## 把同一个模块换到另一台电脑

1. 停止旧主机的图像发送和测速。保留原卡和天线，直接把原 USB 3 数据线接到新主机。只使用一台主机和一条 USB 数据链路。保持基站与核心网运行。若只更换主机，同一实验 USIM 的签约继续有效，主机无需安装 OAI UE 或复制任何鉴权密钥。
2. 优先使用支持 USB ECM 的 Linux 系统。在 Linux 上用 `lsusb -t` 确认有 `cdc_ether`，用 `ip -br -4 addr` 核对新接口和地址。本次模块重启后保留了 ECM 和直通设置。以移远[网卡拨号指南第 3 章](https://forumschinese.quectel.com/uploads/short-url/hjQujbZ7yLjKCdSOWBuk7p0QP4Y.pdf#page=13)和[自动重连说明](https://forumschinese.quectel.com/uploads/short-url/hjQujbZ7yLjKCdSOWBuk7p0QP4Y.pdf#page=22)为参考。该指南为 Windows 列出 RNDIS 和 MBIM，当前 ECM 方案未在 Windows 实测。切换模式会影响后续 Linux 使用，原 RNDIS 在本机有接收帧错误。
3. 卡和模块能自动注册、拨号，电脑上的临时地址与路由不会跟随模块移动。待模块入网后，核对 `AT+QNETDEVSTATUS=2` 和核心网会话地址，避免不同工具同时占用串口。旧主机曾使用的 10.45.0.5 只是一次动态分配。不要将这个地址固定到新主机。
4. 用 `ip -4 route get 10.45.0.1` 检查出口是否为模块网卡，源地址是否为当次会话地址。若缺少地址或路由，按[复现实验步骤](air-test.md#复现实验)配置该接口和单独的 /32 路由。保持 SSH 默认路由不变。用 `ping -I "$dev" -c 6 10.45.0.1` 测试，其中 dev 是新主机刚确认的 USB 接口名。在 UPF 复核 ogstun 的流量。
5. 图像发送程序使用能够通过 UPF 到达的业务地址。若目标换成其他服务器，须另查其路由、服务监听与防火墙。仅能 ping 通 UPF 并不表示发往校园网地址的图像也经过 5G。实际换机后需重新测量。

## 恢复与追溯

- [接入与身份保护记录](air-attach.md) · [实测报告及启动参数](air-test.md) · [完整脱敏数据](air-results.json) · [传输校验脚本](tcp_air_probe.py)
- 基站本机实验仓库的 `private/l20_cots_20261219_baseline/` 保存本次使用的可执行程序、两份射频驱动库、运行配置、清单、启动脚本和测量资料。以该目录中的 SHA256SUMS 核对。该目录没有推送到 GitHub。
- 核心网签约与密钥继续由实验室私有环境保管。仅检出该标签不能从空机重建完整部署。
