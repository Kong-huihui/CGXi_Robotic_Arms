# CGxi C6 通过实验 5G 使用 PRO 6000 上的 Fast-RUA 27B

2026 年 12 月 22 日。已在 C6 右臂完成一次蓝块入灰盒，未启用 ACT。现场照片与视频保留在实验室，仓库仅收录[脱敏结果](results-20261222.json)。

## 先看链路

5060 Ti 本地运行双 D455、SAM3、标定、工具沙箱、规划和 20 Hz 执行器。图像、状态、用户目标、工具描述和历史在决策轮次按需上传。27B 返回工具调用，工位按原有校验执行并把结果带入下一轮。

```text
Fast-RUA DFlashClient → 127.0.0.1:18728
    → UE3 USB ECM → 5G SA → OAI gNB → Open5GS ogstun
    → 10.45.0.1:22727 → PRO 6000 127.0.0.1:18727 → vLLM
```

[新入口](start.py) 复用原控制台的模型检查、启动、心跳和释放逻辑。SSH 禁止端口转发，管理连接只负责服务生命周期。业务由 [transport.py](transport.py) 固定绑定两端网卡，使用专用 TLS 1.3 双向证书。模型 API 保持回环监听。地址、证书或模型不匹配时停止请求，不切换到管理网或 H100。单次推理回复超过 15 秒时工位网关拒收，这是此次选定的试验上限。上游原有推理重试发生在工具执行之前，不会由网关重放已执行的动作。

## 已部署工位的启动顺序

1. 在获准开站的实验室环境中，用管理机的 [lab.py](lab.py) 查看状态。已有站点在运行时不重复启动。沿用 [robots 基线](../../platform/radio/experiments/dual_cots_20261221/gnb_dual.sh)，默认定时 1800 秒。启动和联调需留出模型冷启动及任务执行时间。
2. 等 UE3 注册到实验网。用 link 核对动态地址和近期 UPF 会话，只修改实验模组及到 UPF 的专用路由。该步骤保留 Wi-Fi 默认路由。若模组重启或长期无信号后停在 SEARCH，需在实验卡的管理界面重新选择 00101 并等待接入。
3. 5060 Ti 关闭原版预览，确认没有其他人占用模型与相机。双击 CGxi 根目录的 **RUA27B-5G控制台**，也可执行 [console5g.sh](console5g.sh)。点击启动推理，等待 5G 模型验证成功。控制台不会自动执行任务。
4. 现场人员确认急停、保护、空爪、摆位和工作区后再操作。建议先执行只观察预设。真实任务首次推理前可能调整空爪开度。需要停止时用原控制台停止按钮，紧急情况使用独立硬件急停。发生断链、持物状态不明或报错时先现场确认，不自动重抓、回位或补发动作。结束后释放 GPU，关闭 5G 窗口。

管理机在本仓库根目录逐项执行。使用原实验室的 SSH 清单、已知主机与相应权限，命令本身不会驱动机械臂。

```powershell
python -B fast_rua_c6/rua5g/lab.py status
python -B fast_rua_c6/rua5g/lab.py radio
python -B fast_rua_c6/rua5g/lab.py link
```

## 无运动验证

先退出两个版本的图形控制台。在 5060 Ti 的 CGxi 根目录任选一条运行。每条启动独立模型会话，退出后释放服务，不并行调用。

```bash
/usr/bin/python3 -EsBu fast_rua_c6/rua5g/check.py replay
/usr/bin/python3 -EsBu fast_rua_c6/rua5g/check.py sim
/usr/bin/python3 -EsBu fast_rua_c6/rua5g/check.py vision
/usr/bin/python3 -EsBu fast_rua_c6/rua5g/check.py observe
```

- [replay](replay.py) 需要工位现存的 ng81w4y5 录像和时间表，取 3 轮历史观测，只解析模型返回，不运行代码。
- sim 使用原 blocks.py，种子 42，数量 1。物理仿真和真实控制柜分离。
- [vision](live_vision.py) 只采集两台现场相机，不创建控制柜连接。该辅助入口只做过离线检查。
- [observe](observe.py) 使用 session_read 连接到右臂，仅开放观察和状态工具，并在底层拒绝移动。此入口已做过现场测试。
- 现场正常抓取通过受监督的命令行会话运行。交互版控制台使用同一个网关、模型管理和 general_task.py。界面只做了离线初始化检查。

## 安装与复现

- 仓库根目录和 [platform](../../platform/README.md) 共同组成原始快照。工位与模型服务器须已经安装原项目依赖、相机 SDK、ROS、模型权重及标定。将工位运行代码和隐藏依赖复原后再安装桥接模块。
- 管理机 Python 需要 paramiko 和 cryptography。使用已配置的 remote_ops 或将原清单保存在 platform/management 下的本地忽略路径，主机密钥须已核对。运行 `python -B fast_rua_c6/rua5g/install.py` 同步。首次安装或证书过期才加 `--new-pair`，两端均须停止。证书有效期 90 天，私钥不入库。
- UE 文件在 CGxi/fast_rua_c6/rua5g。PRO 文件在 /home/data/yuzhuo/CGxi/rua/accelerate/rua5g。原控制台、技能、模型权重与控制柜程序未改写。5G 专属 [隔离适配](isolation/bwrap) 优先复用原系统 bwrap。用户命名空间不可用时，用 sudo 建立同等只读挂载，仿真网络仍隔离，真机使用独立共享内存和原会话锁。加载任务代码前切回普通账户并丢弃能力。未修改系统全局权限。
- [audit_path.py](audit_path.py) 在 UE 传入 ECM 接口，在 PRO 传入 ogstun。后接当次 UE 的业务 IPv4 地址及本地 JSON 输出路径。只统计该连接的 TCP 包头、载荷字节和接口增量，不保存图片或登录信息。停表用 SIGTERM，最长 1800 秒。runs 中的 ue.jsonl 和 edge.jsonl 可按 request 关联，按同机时长统计，避免跨主机时钟误差。

## 实测范围

回放 3 轮、Isaac Sim 6 轮、两次成功只读观察共 4 轮、真机抓放 7 轮，两侧共匹配 20 个 chat 请求。真机任务首末事件相隔 51.123 秒，单轮网关均值 2.446 秒。消息正文上行 1,809,056 B，下行 7,867 B。真机窗口内两端统计的 TCP 载荷均为上行 1,824,392 B、下行 31,405 B，包含模型探测与加密开销。两端抓包内核丢弃均为零。此指标不能证明空口零丢包。

首轮预检曾遇到控制柜未回应、相机被占用和隔离启动失败，均在抓取前解决。真机本轮只执行 1 次，没有据此估计长期成功率。边缘原计时从收到请求头开始，包含读取剩余请求体；两端耗时之差不能解释为无线 RTT。新日志增加 body_read_ms 以便以后拆分。
