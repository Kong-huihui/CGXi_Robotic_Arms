# L20 商用模组首次入网记录

2026-12-19 北京时间。接续 card-preflight.md 的发卡记录。基站使用 Pro6000 和原有射频盒，终端为 L20 与 USB 3.0 RNDIS 的 RM500U-CNV。按现场描述两端距离约 1 米。未使用软件 UE。

## 身份保护和接入

- 模块读到新增实验签约，选择 n78、NR5G-SA，PLMN 001-01。原来的 APN 为 cmnet，CID 1 已设为 internet。要单独核对自动拨号的 CID 2。
- 22:50 首次随机接入和 RRC 成功，核心网对卡片预装的 Profile B 公钥编号 1 无法解密。原核心网编号 1 使用 Profile A，不能直接覆盖。在 UDM 模板和运行配置 hnet 下新增独立条目，仅重启 UDM。原六个条目与原签约保留。
- 新条目使用 id 7、scheme 2、文件 /opt/oranlab-open5gs-configs/hnet/.lab-keys/sa-profile-b-7.pem。UDM 端生成独立 P-256 密钥，私钥仅保存在本机受限目录并在同一主机权限隔离的备份目录留副本。仓库不包含私钥。迁移 UDM 时须安全迁移对应文件，重新生成同一编号的不同密钥会导致原卡无法接入。
- 经授权用 USIM 逻辑通道更新 EF.SUCI_Calc_Info 中的公钥及编号、EF.Routing_Indicator 的默认值，逐字节核对，并在模块重新加载后再次回读。保留 Profile B、Milenage 及原鉴权材料。
- 22:56:42 AMF 记录注册完成，RRC 安全模式成功，ciphering 2 / integrity 2。曾失步一次。22:57:13 模块再次注册，22:57:16 创建 internet 数据会话，SST 1、SD 000001，默认 QFI 1、5QI 9、DRB 1。未开通独立 IMS 服务。
- 记录到 Open5GS 的路由指示顺序警告。卡内回读为 F0 FF FF FF，AMF 日志显示 [f,f,f,0] 并回退到路由指示 0。已完成加密身份认证。该互操作细节仍待核查，不能据此宣称完整的一致性认证。

## 空口与路径

复用 n78-100mhz-inband-20261114，273 PRB、30 kHz、PCI 0、SSB ARFCN 623328、dl5ul4。基站运行配置 SHA-256 为 7482ebc486959f0b9857c65d0a0ed3b2eaf1406fbd4008102a8e953c1d4238bb。接收数字移位 3、发射回退 26、上行仅开放低半带、上下行 64QAM 表，保留之前的调度限制。

初始 RNDIS 模式下在 L20 添加仅指向 UPF 的 /32 临时路由，管理口默认路由保留。首次 6 次 ICMP 应答全部返回，平均 RTT 17.092 ms。UPF 的 ogstun 抓包可见对应的请求和应答。双栈初测 TCP 控制连接握手后停滞，3 Mbps UDP 探测中上行 0/624、下行 624/624 包到达。GTP-U 检查显示 IPv4 TCP 带 QFI 1，另有 IPv6 无 QFI 下行与 DRB 5 告警。初次注册成功不能作为吞吐测试结论。
