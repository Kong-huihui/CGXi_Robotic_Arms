"""Write the bounded optimization outcome without converting a short peak into a pass."""
import datetime
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
A = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import run_robot_uplink as delivery

def read(path):
    return json.loads((ROOT/path).read_bytes())

def traffic(case, protocol='tcp'):
    raw = read('evidence/'+case+'-'+protocol+'/result.json')
    control = read('evidence/'+case+'-control/outcome.json')
    assert control['cleanup'] == 'owned_supervisors_exited'
    item = {k:raw.get(k) for k in ('direction','protocol','congestion','requested_seconds',
        'receiver','receiver_mbps','sender','full_window','error','offered_mbps','udp_receiver_counter_audit')}
    item.update(case=case, cleanup=control['cleanup'], source='evidence/'+case+'-'+protocol+'/result.json')
    if protocol == 'tcp':
        p = ROOT/'evidence'/(case+'-tcp')/'receiver-windows.json'
        if p.exists():item['receiver_interval_accounting'] = json.loads(p.read_bytes())
    return item

assert read(A.relative_to(ROOT)/'final-health.json')['verified'] is True
long = traffic('ulfixlong282_20261119')
repeat = traffic('ulrestore290_20261119')
udp = read(A.relative_to(ROOT)/'udp292-diagnostic.json')
udp_failure = read(A.relative_to(ROOT)/'udp291-diagnostic.json')
dl = traffic('dlrecover281_20261119')
assert all(x['full_window'] is True for x in (long,repeat,dl))
assert udp['accepted'] is False and udp['diagnostic_receiver']['lost_packets'] == 57
for name in ('uludp25_292_20261119','uludp40_291_20261119'):
    assert read('evidence/'+name+'-control/outcome.json')['cleanup'] == 'owned_supervisors_exited'
for case in ('ulfixlong282_20261119','ulrestore290_20261119','uludp25_292_20261119'):
    assert delivery.selected_manifest(case)['verified'], case+' profile mismatch'
accept = read('evidence/ulfixlong282_20261119-control/robot-uplink-acceptance.json')
repeat_accept = read('evidence/ulrestore290_20261119-control/robot-uplink-acceptance.json')
assert accept['configuration_gates_passed'] and repeat_accept['configuration_gates_passed']
assert accept['stable_UL50_passed'] is False
recovery = read('evidence/dlrecover281_20261119-recovery/result.json')
assert recovery['passed'] is True and len(recovery['cycles']) == 1
c = recovery['cycles'][0]
recovery_summary = {'case':recovery['case'], 'passed':True, 'cycles':1,
    'actual_outage_seconds':c['actual_off_seconds'], 'recovery_seconds_after_restart':c['recovery_wall_seconds'],
    'same_UE_process':True, 'kind':'resynchronization plusRRCSetup fallback; notcontext-preserving seamlesshandover',
    'fresh_security_PDCP_UL_config_gates':True}
report = {'generated_UTC':datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'work_phase':'Boundedoptimization anddeliveryverification complete;50Mbps target NOTachieved',
    'stable_UL50_passed':False, 'selected_profile_sha256':delivery.PROFILE_SHA,
    'selected_manifest_sha256':delivery.MANIFEST_SHA, 'selected_profile_longrun':long,
    'selected_profile_current_repeat':repeat, 'selected_profile_UDP25_diagnostic':udp,
    'failed_UDP40_diagnostic':udp_failure,
    'selected_profile_independent_DL':dl, 'controlled_recovery':recovery_summary,
    'longrun_continuity':accept['profile']['continuity'],
    'longrun_measured_interior_events':accept['measured_window_events'],
    'repeat_measured_interior_events':repeat_accept['measured_window_events'],
    'rejected_peak_and_followup':[traffic('ulcores287_20261119'),traffic('ulsplitlong288_20261119'),traffic('ulrupool289_20261119')],
    'failed_before_fix':traffic('ullong280_20261119'),
    'all_experiments':'audit_resync_20261114/timing/ul50_20261119/experiment-index.json',
    'standards_and_methods':read(A.relative_to(ROOT)/'standards-and-methods.json'),
    'installed_and_idle':read(A.relative_to(ROOT)/'final-health.json'),
    'limitations':['No stable50Mbps demonstrated;55Mbps60s peak failed900s validation.',
      'Finite testbed verification, notunlimiteduptime, RF certification oractualrobotimage latency.',
      'BBR TCP capacity andUDP offeredload are independent tests; noalgorithm-independent guarantee.',
      'NumericIQgain andPRACH reference are not calibratedRFpower/EVM/ACLR measurements.',
      'Previoussupplier200MbpsDL andX310100MbpsDL arehistoricaldifferentprofiles, notsameconfiguration ULbenchmarks.',
      'E2 isdisabled inthroughputprofile; ROS2/Isaac/SO101 image/control coexistence isnotjointlyvalidated.'],
    'github_checkpoint_before_final':'e0034b1e5a623fa38a97fc188a03789ef5685035',
    'final_backup':'Thisreport andallsource/evidence are includedin finalcheckpoint; actualpushedcommit isreported afterremote readback.'}
(A/'final-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
w = accept['receiver_intervals']['minimum_rolling_60_interval_window']
ur = udp['diagnostic_receiver']
block = f'''<!-- UL50_CURRENT_BEGIN -->
## 2026-11-19 上行优化：当前交付与未达成目标

**稳定50 Mbps以上尚未达到。** 保留的配置在282独立测试中完成{long['receiver']['seconds']:.6f}秒真实上行，平均{long['receiver_mbps']:.6f} Mbps、0次TCP重传；最差连续60个报告区间{w['receiver_mbps']:.6f} Mbps。随后同配置290复测{repeat['receiver']['seconds']:.3f}秒为{repeat['receiver_mbps']:.6f} Mbps、{(repeat['sender'] or {}).get('retransmits')}次TCP重传，仍有性能波动，不能承诺持续44Mbps。282双端进程身份连续性验证通过，全部接收区间均非零，保守日志内部范围没有重同步、T310、IDLE或断言；同时保留561次PBCH解码错误，不能写成无线链路完全无错误。

| 独立测试 | 实收Mbps | 接收时长 | 说明 |
|---|---:|---:|---|
| 保留配置282，单流BBR上行 | {long['receiver_mbps']:.6f} | {long['receiver']['seconds']:.3f}秒 | 15分钟有限窗口，非50Mbps达标 |
| 回退后当前复测290，单流BBR上行 | {repeat['receiver_mbps']:.6f} | {repeat['receiver']['seconds']:.3f}秒 | TCP重传{(repeat['sender'] or {}).get('retransmits')}次 |
| 诊断292，UDP发送负载25Mbps | {ur['receiver_mbps']:.6f} | {ur['seconds']:.3f}秒 | 丢包{ur.get('lost_packets')} / {ur.get('packets')}；不是零丢包验收或不限速容量 |
| 失败诊断291，UDP发送负载40Mbps | 35.185206 | 187.430秒 | 发送180秒，接收拖尾7.43秒，丢包63044/749997，拒绝验收 |
| 保留配置281，独立下行 | {dl['receiver_mbps']:.6f} | {dl['receiver']['seconds']:.3f}秒 | 当前上行优先比例的下行结果 |
| 线程分核287，BBR上行 | 55.000430 | 60.054秒 | 短测峰值，未采用 |
| 同分核方案288，BBR上行 | 30.653162 | 900.040秒 | 长测退化，1079次TCP重传，已回退 |

正常停站{c['actual_off_seconds']:.6f}秒后，同一UE进程在基站重启{c['recovery_wall_seconds']:.6f}秒后恢复，新的安全协商、PDCP100及UL配置验证通过。恢复是重同步后RRCSetup回退，不是保留上下文的无缝切换。当前吞吐配置关闭E2；真实机器人图像帧、ROS2/Isaac/SO101控制并发及单向deadline尚未联合验收。UDP抖动或TCP RTT也不能替代图像单向时延。

UDP40试验的客户端错误报告零丢包，与接收端63044丢包相矛盾，严格交叉核验因此拒绝了该次测量。独立服务端188个区间累计824343600字节，且恰好等于(749997-63044)×1200，与客户端返回的接收字节一致；由此单列失败诊断35.185206Mbps及8.405900%丢包。UDP25也发现相同的客户端假零丢包问题；服务端181个区间累计562429200字节、57丢包，且等于(468748-57)×1200，对应实收24.989875Mbps及0.012160%丢包。两次均保留原JSON，不伪造成功result.json、不放宽验收；25Mbps不是零丢包承诺，也不能替代50Mbps容量目标。图像业务需要继续验证应用层重传/帧完整性与时延，不能仅凭吞吐数字视为已完成端到端验收。

当前配置：n78中心3350.82MHz，100MHz/273PRB/30kHz，单层CP-OFDM，每5ms的3个DL槽、10D/4F/0U特殊槽及6个UL槽；4个F符号留作收发保护，不调度业务。PUSCH通常最多135PRB，使用标准表自适应QPSK/16QAM/64QAM，不能写成全100MHz的PUSCH资源全部使用。DL最高MCS17，UL最多28；原生4个AL2候选，每UE每TDD槽最多两条UL DCI。保留CRC、HARQ、RLC、安全处理及物理层断言。当前基站工作线程恢复14,15，RU线程池恢复原配置，未采用分核或FFT试验。

保留的关键代码修复是：按实际PDCCH资源去重，允许同槽不同资源上的独立UL调度；限制每UE每槽的UL DCI数量；修正无效UL PDU删除时递减指针而没有递减队列计数的问题。280的900秒试验曾在465.613秒时触发Qm断言，失败完整保留；没有屏蔽断言或把失败运行的前段拼成成功长测。282修复后完成15分钟，但这次运行没有再次出现该无效RIV，因此该异常分支直接验证依据是提取真实函数的旧错复现与ASan/UBSan检查。

这些参数与实现选择依据[TS38.331的TDD及SearchSpace定义](https://www.etsi.org/deliver/etsi_ts/138300_138399/138331/16.20.00_60/ts_138331v162000p.pdf)、[TS38.214的PUSCH过程与MCS表](https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/18.03.00_60/ts_138214v180300p.pdf)，以及[3GPP TR38.822基础UE能力的ATIS原文](https://atisorg.s3.amazonaws.com/archive/3gpp-documents/Rel15/ATIS.3GPP.38.822.V1501.pdf)。可以在论文中表述为“基于3GPP NR/OAI并披露修改的真实空口研究平台”，披露上述资源限制、数值IQ适配、固定未标定PRACH参考和实测窗口；**不能表述为已经通过完整3GPP协议或射频一致性认证**，EVM、ACLR和绝对发射功率尚无仪器认证数据。

本机复现入口如下。case名唯一，默认单流BBR，保留TCP测量开始后的全部区间；射频启动和接入发生在吞吐测量之前。测试结束自动停止本次射频，不是常驻服务部署：

```powershell
python -u -X utf8 run_robot_uplink.py robot_ul_YYYYMMDD_unique --seconds 900
```

加`--dry-run`只核查命令。严格UL50验收未通过时返回非零，完整测试结束不等于容量达标；`--direction dl --recover --seconds 60`独立验证一次30秒停站恢复。发送端和接收端分别绑定oaitun_ue1、ogstun，并核对实际路由；报告采用真实接收字节除以完整实际时间，不省略启动/低速段，不采用MAC调度器显示的goodput替代交付量。

完整报告：`audit_resync_20261114/timing/ul50_20261119/final-report.json`。全部成功、失败及取消试验见同目录`experiment-index.json`；关键修复与结果持续备份至GitHub的`experiment/dpdkrf-migration-20261113`分支，最终提交号以推送回读后的交付消息为准。以下章节均为历史记录，其旧配置和启动命令不能替代本节当前入口。
<!-- UL50_CURRENT_END -->'''
for name in ('RADIO_RUNBOOK.md','MIGRATION_STATUS.md','audit_validity_20261114/PAPER_METHODS_ZH.md'):
    p = ROOT/name
    text = p.read_text(encoding='utf-8')
    text,n = re.subn(r'<!-- UL50_CURRENT_BEGIN -->.*?<!-- UL50_CURRENT_END -->', lambda _:block, text, count=1, flags=re.S)
    assert n == 1, name
    p.write_text(text,encoding='utf-8',newline='\n')
print(json.dumps({'stable_UL50_passed':False,'long_Mbps':long['receiver_mbps'],'repeat_Mbps':repeat['receiver_mbps'],'UDP_diagnostic_Mbps':ur['receiver_mbps'],'recovery_seconds':c['recovery_wall_seconds'],'documentation_updated':True}))
