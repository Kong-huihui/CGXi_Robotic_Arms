"""Build a concise repository report from retained full-window measurements."""
import json
import hashlib
from pathlib import Path

cases=[('software158','RLC原策略，BBR，5分钟'),('software159','RLC原策略，BBR，10分钟'),
       ('rlcoff166','新二进制，原RLC策略'),('rlcon167','最高等待SN，BBR，10分钟'),
       ('cubic168','同无线配置，CUBIC'),('cap169','BBR，仅MCS上限20'),
       ('ul171','同无线配置，上行'),('pdcpctrl173','CUBIC，显式PDCP100ms控制'),('pdcp172','PDCP200候选，启动失败'),('pdcp174','CUBIC，PDCP重排200ms独立重试'),
       ('long170','最终组合，连续20分钟')]
rows=[]
for case,label in cases:
    p=Path('evidence')/(case+'-tcp')/'result.json'
    if not p.exists():
        control=Path('evidence')/(case+'-control')/'outcome.json'
        if control.exists() and json.loads(control.read_text(encoding='utf-8')).get('failure'):
            rows.append(f'| {case}：{label} | — | — | 未进入测速 | — | — |')
        continue
    d=json.loads(p.read_text(encoding='utf-8'))
    w=p.with_name('receiver-windows.json')
    windows=json.loads(w.read_text(encoding='utf-8')) if w.exists() else {}
    valid=(d.get('full_window') is True and d.get('error') is None and d.get('client_exit')==0
           and d.get('protocol')=='TCP' and d.get('streams')==1 and d.get('name')==case+'-tcp')
    if windows:
        assert windows.get('case')==case and windows.get('source_sha256')==hashlib.sha256(p.with_name('client.json').read_bytes()).hexdigest()
    minimum=(windows.get('minimum_rolling_60_interval_window') or {}) if valid else {}
    minute=f"{minimum['receiver_mbps']:.2f}" if minimum else '—'
    rate=f"{d['receiver_mbps']:.2f}" if valid else '无效窗口'
    rows.append(f"| {case}：{label} | {d.get('direction')} | {(d.get('receiver') or {}).get('seconds',0):.1f} | {rate} | {minute} | {(d.get('sender') or {}).get('retransmits','—')} |")

text='''# 光口迁移与通信底座：本轮结果

工作窗口为北京时间2026-11-13 23:25至2026-11-14 07:25。任务使用本机SSH编排自有Pro6000基站和5070Ti UE，供应商两台主机作为代码/历史/离线对照。没有搬动硬件、重启四台电脑或停止他人的训练任务，也没有启动机械臂动作。

## 实测结果

以下有效测速均为通过 `oaitun_ue1/ogstun` 的真实空口TCP单连接接收端结果，包含TCP启动及测量内全部低速时段；无线接入阶段不在吞吐分母中。不以管理网速率、UDP发送速率或自动重启后的拼接片段替代。速率单位Mbps；滚动窗口保留实际时间戳，接入失败也单独列出。

| 试验 | 方向 | 秒 | 完整窗口接收速率 | 最低滚动60秒 | TCP重传 |
|---|---|---:|---:|---:|---:|
'''+ '\n'.join(rows)+'''

十分钟里程碑 `rlcon167` 的十个一分钟窗口均超过100Mbps，最低109.70Mbps；最低滚动60秒107.13Mbps。它有4058次TCP重传，不能称为无丢包。最终长测及各候选的取舍以本报告开头和 `MIGRATION_STATUS.md` 为准。上行独立报告，不声称双向都超过100Mbps。

## 做了什么，证据有多强

- **光口适配和版本核对。** 核对实际DPDKRF设备、双端不同控制ABI、控制回执、绑定网口及实际加载库；用独立迁移目录保留旧工程。修复控制包越界复制及无界等待，引入有限幂等重试和硬件目标状态门禁。同步配置不再只凭一条“set freq”日志判成功。
- **主机处理链。** RLC/PDCP队列和timer曾与实时无线线程争抢CPU并持共享锁；调整该会话的CPU布局后消除已观测到的毫秒级持锁阻塞。单独定位gNB与UPF的UDP socket丢包，计数增长曾与TCP重传逐秒吻合；GTPrx绑定与UPF特定socket缓冲调整后，后续测试这两处丢包计数为0。调整不扩大到其他用户的进程或全系统网络参数。
- **可用无线配置。** 固定接收尺度、软件连续频偏补偿、6个UE worker、D3、MCS上限19及饱和数值路径形成目前已验证组合。并非每个参数都能从非完全匹配的历史试验中独立归因，成功以整套实测配置为依据。
- **RLC丢包恢复。** 原策略和供应商相同，尾部一批数据完全丢失、没有新数据时，可能每45ms只恢复一小段。真实RLC状态机和STATUS编码器模型中，400个尾部SDU恢复18.447秒；最高等待SN策略在同模型为96ms。新策略默认关闭，通过显式profile启用，实机167未复现旧159约13秒的稀疏恢复停顿。实机没有逐次记录timeout所选SN，且两次基站网卡丢包量不同，因此不能把一次长测改善解释为严格排除所有混杂的因果证明。
- **失败候选有回退。** TX零数据缓存试验165在约83秒业务后出现UE发送时序积压和队列断言，整段测速无效；已精确回退。它崩溃前较快且基站接收丢包为0，但单轮证据没有确定缓存是首因。RX mbuf复用、增加流水线延迟、无约束提高MCS等没有稳定收益的候选均未作为推荐默认。

## 为什么没有宣称恢复200Mbps

已核实供应商2026-11-03原始单流TCP下行194.09/200.98Mbps，都是约30秒窗口；该历史运行是SISO、64QAM，不是靠多连接或额外MIMO流。当前MCS19较可靠，MCS20有部分失败，MCS21在最接近条件的样本中93/94失败。历史MCS28与当前19的编码速率差足以解释相当一部分效率差，但这尚不能区分实际信号质量、共同I/O路径与实时处理失步。

把供应商参考gNB换到当前共同I/O与自有主机上，仍只有约91Mbps；参考UE也未恢复200。这缩小了“我们新增某段调度代码单独造成全部差距”的可能性，不能全面排除PHY或共同适配层。选定数值路径自测与单个高SNR便携参考仿真正常，也不等于现场真实LLR和全部高码率场景正常。

基站实际PCIe为16GT/s×4，UE为5GT/s×4；物理槽宽不能单独解释结果。仍有基站DPDK接收缺包和UE反馈/实时序列异常证据，没有通过搬回供应商主机复测来彻底分离平台因素。下一项最有信息量的软件工作是捕获少量失败MCS20/21的精确metadata及LLR/IQ离线回放，并记录首次发送timestamp与nextTS不匹配、barrier积压；不能靠盲目扩大队列或取消断言解决。

上行还有配置边界：保持当前单层、type1连续分配和135–138中心PRB黑名单时，单个PUSCH最多135PRB；每5ms有2个完整UL时隙和4个UL符号。即使按256QAM、忽略所有DMRS/控制/编码/TCP开销，无开销上界也只有 `135×12×8×(2×14+4)/0.005 = 82.944Mbps`。这不是可达到的实测速率；它说明若以后要求上行也100Mbps，需要重新设计上行资源配置，不能只用当前MCS或TCP参数承诺。共同黑名单也不能单独解释供应商历史20Mbps与当前11.75Mbps的差值。

## 使用和备份

本机简化入口：`python run_communication_profile.py 新的case名 --seconds 300`。详细行为、CUBIC/上行对照与严格回退见 `RADIO_RUNBOOK.md`；四机、ROS2动态切换、ORAN优先级、Isaac/SO101的源码和历史提交导航见 `ARCHITECTURE.md`。本轮未宣称重新验收全部机器人应用组合。

GitHub：`Kong-huihui/ORANLab`，分支 `experiment/dpdkrf-migration-20261113`。关键节点已保存源码补丁、构建/回退收据、脱敏原始测速JSON、配置和复现工具。密码、SIM、原始鉴权日志及大体积IQ不提交。新RLC main为 `8caa7fc67ffd2a29686c7ceced9878a3efc619877ce6a581fa259f87ad9c57a8`，gNB lower为 `997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8`。
'''
Path('EIGHT_HOUR_REPORT.md').write_text(text,encoding='utf-8',newline='\n')
print('Wrote concise report with',len(rows),'completed measurement rows')
