# 商用 5G 模块联调方案 · L20 与 RM500U-CNV

**用途**　自有基站和核心网连接商用 5G 模块，用于机器人图像上行、连接测试与吞吐复测。UE 侧使用实体模块和实验 USIM。本次已验证的配置为 Linux ECM 直通。

**[当前方案、实测结果与换电脑注意事项](MODULE-BASELINE.md)**　·　Git 标签 `baseline/cots-5g-module-20261219`

## 早期接入核验

2026-12-19，原 UE 射频设备已送修。现场使用领航创智 LH6GMZ01 外盒，USB 实际枚举移远 RM500U-CNV，四根天线，距基站约 1 m。原卡完成小区发现对照，随后新卡已完成[读卡器鉴权和核心网开户](card-preflight.md)。新卡现已完成[加密注册和业务接入](air-attach.md)，实测结果和当前 ECM 配置见[上下行报告](air-test.md)。下文保留发卡前的排查记录。

## 发卡前的主机与供电

- 一根 USB 线已同时供电和传数据。Linux 识别 2c7c:0900，协商 5000 Mbit/s，驱动为 rndis_host 和 option。该速率表示 USB 链路速率。
- 模块回报 USB 模式 3、NAT 模式 1。主机拿到 192.168.42.2/24，绑定 USB 网卡 ping 模块 192.168.42.1 两轮分别收到 3/3、4/4 个回应。保持原有有线管理路由。
- 搜网期间未观察到 USB 复位或掉线。持续上行的供电余量仍待验证。外盒另有 ETH 和 DC 口，当前无须插网线。未取得外盒双路供电说明，不自行并接直流电源。

## 空口对照

使用现有 001-01、TAC 1、n78、100 MHz、30 kHz、273 PRB、PCI 0、SSB ARFCN 623328、DL5/UL4 的实验配置。两次开站均有 AMF 的 N2 连接记录，配置与之前 7 m 实验的 run.conf SHA-256 相同。

`7482ebc486959f0b9857c65d0a0ed3b2eaf1406fbd4008102a8e953c1d4238bb`

| 基站状态及记录 | 模块模式 | AT+COPS=? 中的目标 | 结果 |
| --- | --- | --- | --- |
| 开站 l20_scan_1219_01 | NR5G，n78 | 未见 00101 | 该次只返回 LTE 网络 |
| 开站 l20_scan_1219_sa02 | NR5G-SA，n78 | (1,"","","00101",11) | 可发现，C5GREG 为 0,8，QENG 为 LIMSRV |
| 关站对照 | NR5G-SA，n78 | 00101 消失 | 仍可见另外两个 NR 网络 |

第一个模式的单次结果不能证明它始终无法接入。第二次搜网只证明发现目标广播。没有强制注册，AMF 未收到目标注册请求，不能据此诊断鉴权失败。两次停站均以 0 退出，最后一次核验 AMF 的 gNB 数回到 0。测试后通过 AT 回读确认恢复 NR5G、n78、自动选网。ModemManager 已重新接管，调制解调器编号可能改变，先用 `mmcli -L` 查看。

## 原卡与开户前的签约

模块能读到 SIM 且 CPIN READY。用完整 IMSI 精确比对，现有卡在供应商原核心网中有一条记录，在自有 Open5GS 中无记录。记录命中不代表已验证卡内密钥。此轮未读取鉴权密钥明文，未复制签约、改卡、改 APN 或改默认路由。

| 参数 | 供应商环境或现卡 | 自有网络 |
| --- | --- | --- |
| PLMN | 466-92 | 001-01 |
| TAC | 100 | 1 |
| 切片 | SST 1，SD 字段为 FFFFFF | SST 1，SD 000001 |
| 数据接入点 | 模块 CID 1 是 ctnet，供应商 SMF 含该 DNN | 两条签约均为 internet，5QI 9 |

保持原卡不动，先确认其授权及开卡资料。若保留不同归属网的卡，需单独验证选网、归属网路由、漫游及鉴权，单独改 APN 或登记 IMSI 都不够。勿将基站改成供应商的 PLMN 来规避这些检查。

## 新实验 USIM 的填写与验证

1. 仅对有写卡授权、明确支持编程的实验 USIM 操作。模块断电后再取卡。用配套软件或 pySim 先识别读卡器、卡型与应用，确认对应 ADM1 可用。未知 ADM1 时停止，不猜码。保留原卡和原始开卡资料。
2. 从自有测试号段选一个未占用的 15 位 IMSI，开头 00101。写入前再次检查 Open5GS、设备台账及离线卡。卡侧设置 MCC 001、MNC 01、MNC 长度 2，按卡商配置同步 USIM 身份和归属网相关字段。若有优选网络项，应允许 NR。不要照抄其他 UE 的身份。
3. 选用与核心网相符的 Milenage。使用该卡独立的 128 位 K 和 128 位 OPc，两者各为 32 个十六进制字符。使用安全的离线发卡工具生成或使用该实验卡的专属发行资料。核对工具选择 OPc 模式。不要将 OPc 填进 OP 输入框，不在聊天、命令行、日志或 Git 中记录密钥。未确认卡型及写入范围时不要覆盖 ICCID、管理码或其他文件。
4. 在 Open5GS WebUI 新增一条独立签约，填对应的 IMSI、K、OPc，鉴权 AMF 为 8000（十六进制）。默认 S-NSSAI 填 SST 1、SD 000001，DNN 为 internet，5QI 为 9。保留两条旧签约。卡片回读只核验可读的非秘密字段，密钥匹配由实际鉴权验证。
5. 装卡上电，模块选择 NR5G-SA、n78，业务 APN 设为 internet。先记录当前上下文与自动拨号 CID，确认实际使用的 CID，再按厂商文档配置。不要覆盖 IMS 上下文。避免 ModemManager 与手工 AT 命令同时占用串口。
6. 验证 C5GREG 的注册状态值为 1 或 5，并核对服务网、小区、AMF 注册成功和 SMF 的 PDU 地址。现有 192.168.42.2 只属于模块局域网。验证业务时让目标 10.45.0.1/32 单独经 USB 网关转发，核对路由、绑定 USB 网卡并同时检查 UPF 的 ogstun 流量。保留有线 SSH 默认路由。最后再做持续上行和供电稳定性测试。

## 参考

- [移远 RM500U 系列规格书，第 2 页](https://quectel.com/content/uploads/2024/04/Quectel_RM500U_Series_5G_Specification_V1.4.pdf?wpId=113114#page=2)
- [移远 RG200U-CN 和 Rx500U-CN 网卡拨号指南](https://forumschinese.quectel.com/uploads/short-url/hjQujbZ7yLjKCdSOWBuk7p0QP4Y.pdf#page=13)
- [Open5GS 签约说明](https://open5gs.org/open5gs/docs/guide/01-quickstart/) 与 [漫游架构](https://open5gs.org/open5gs/docs/tutorial/05-roaming/)
- [pySim 手册的 verify_adm 章节](https://downloads.osmocom.org/docs/pysim/master/osmopysim-usermanual.pdf#page=37)
