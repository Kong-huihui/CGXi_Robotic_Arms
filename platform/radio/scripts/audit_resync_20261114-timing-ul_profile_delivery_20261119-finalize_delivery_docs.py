"""Write the final measured scope into existing handover documents."""
from pathlib import Path
import datetime,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
r=json.loads((HERE/'final-report.json').read_text(encoding='utf-8'))
rows=r['case_results'];ul,dl,udp,failed,paced=rows
def number(value):return '无完整接收结果' if value is None else f'{value:.6f}'
def duration(row):return '未完成' if not row['receiver'] else f"{row['receiver']['seconds']:.6f}秒"
table='| 测试 | 实际接收Mbps | 实际接收时长 | 结论 |\n|---|---:|---|---|\n'
for label,row,note in [('上行BBR不限速251',ul,'完整窗口；0次TCP重传'),('下行BBR不限速252',dl,'恢复后独立窗口；0次TCP重传'),
    ('上行UDP设定20Mbps253',udp,'独立接收计数对账；0/124999丢包'),('上行CUBIC不限速254',failed,'75秒超时；失败保留'),
    ('上行CUBIC设定20Mbps255',paced,'受控业务负载，不是容量成绩')]:
    table+=f"| {label} | {number(row['receiver_Mbps'])} | {duration(row)} | {note} |\n"
assert all(x['cleanup']=='owned_supervisors_exited' and x['controller_failure'] is None for x in rows)
assert ul['full_window'] and dl['full_window'] and udp['full_window']
assert all(x['gnb_rx_cold_verified'] and x['ul_cold_verified'] and x['ue_table_cold_verified'] for x in rows)
marker='## 2026-11-19 最终上行交付结果'
section=marker+'\n\n'+table+f'''
建议配置为n78带内100MHz/30kHz/单层、每5ms的5DL+6D/4F/4U混合时隙+4UL、UL table0自适应、低端135PRB限制及gNB接收x8。原7DL2UL比例修复后为17.352802Mbps/300.079969秒；改变时隙比例后上行达到{ul['receiver_Mbps']:.6f}Mbps/900.069699秒。50–80Mbps上行和200Mbps下行未在本轮达到，3DL6UL失败不采用。

900秒窗口双端各181个进程身份样本通过，901个接收报告区间均非零，最差连续60个报告区间32.344036Mbps。保守日志时间范围内没有重同步、T310或IDLE事件，保留一次PBCH解码错误；不能将其写成完全没有无线错误或永久可用保证。gNB新增接收缩放全进程检查227,429,867,520个分量，饱和0，两端主用网卡计数无丢包/错误。上行满载TCP RTT中位20.8895ms是发送端TCP_INFO，不是单向图像时延。

正常停站30.000090秒后，同一个UE进程在gNB重启11.182613秒后恢复ping；随后20秒下行93.896197Mbps，再独立测得上表60秒下行。新安全协商、DRB1 PDCP100及UL table0重新收到并应用，TDD沿用同小区的已接收SIB1并核对新gNB配置。恢复类型为同进程重同步后RRCSetup回退，不是保留上下文的无缝切换。

不限速CUBIC254后段停止推进，624次sender重传，RTT中位483.853ms、最高786.708ms，75秒超时且无完整receiver。没有观察到重同步或NIC计数丢包；现有证据不足以唯一归因于算法或某个协议模块。它限制了“任意TCP满载均可靠”的结论，不能删除失败后只展示BBR。255是另外的20Mbps应用发送节奏测试，设置与结果明确分开，不能当作不限速容量或声称修复了254。

UDP253的服务端最终0字节字段与其61个真实接收区间矛盾。区间累计149,998,800字节、客户端返回的接收摘要、包数/丢包/抖动/时长逐项相符，实收19.982955Mbps；原JSON和原result保留，单列udp253-reconciled.json解释。iperf抖动0.697601ms不等于单向时延。新UDP读取器已加入这一严格交叉核对，并拒绝计数冲突；没有采用发送目标替代接收量。

本轮完成后已停止本次无线进程，保留已验证的x8适配器和显式启动参数。启动/恢复/回滚见RADIO_RUNBOOK.md。当前支持的是已测负载和有限窗口的研究底座；真实图像帧、控制并发及deadline尚未联合验收。论文使用标准参数和真实空口计数，披露接收数值适配、固定未标定功率参考及UL资源限制；不宣称完整3GPP或射频EVM/ACLR认证。

机器可读总报告：`audit_resync_20261114/timing/ul_profile_delivery_20261119/final-report.json`。原始失败、全部独立窗口和对应哈希都保留。

'''
for relative in ('RADIO_RUNBOOK.md','audit_validity_20261114/PAPER_METHODS_ZH.md'):
    p=ROOT/relative;t=p.read_text(encoding='utf-8');assert marker not in t
    p.write_text(section+t,encoding='utf-8')
p=ROOT/'MIGRATION_STATUS.md';t=p.read_text(encoding='utf-8');assert marker not in t
p.write_text(section+t,encoding='utf-8')
p=ROOT/'audit_resync_20261114/ACTIVE_STATE.json';v=json.loads(p.read_text(encoding='utf-8'))
v['previous_selected_service_profile']=v.get('selected_service_profile')
v.update(radio_state='RF OFF. Completed251..255 and cleanup; x8gNB receive adapter remains installed, explicitshift3 required.',
    current_acceptance=f"UL BBR33.396889Mbps/900.069699s; DL BBR98.180357Mbps/60.0008s; UDP20offered19.982955received/loss0; CUBIC unlimited254failed; CUBIC20offered255receiver={paced['receiver_Mbps']}; one30soutage recovery11.182613s. Finite/test-specific scope, not full3GPP certification.",
    next='Use documented profile for compressed-image workload; unrestricted CUBIC stall remains unresolved. No additional RF sweep or hardware action scheduled.',
    selected_service_profile={'name':'robot_upload_dl5ul4_rx8','UL_capacity_case':ul['case'],'DL_case':dl['case'],
        'UDP_offered_load_case':udp['case'],'TCP_offered_load_case':paced['case'],'unlimited_CUBIC_failure':failed['case'],
        'gnb_rx_digital_shift':3,'tdd_profile':'dl5ul4','force_UL_table0':True,'rf_plan':'n78-100mhz-inband-20261114',
        'full_report':'audit_resync_20261114/timing/ul_profile_delivery_20261119/final-report.json','permanent_service_installed':False},
    updated_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
v['ul251']['new_profile_DL_and_recovery_pending']=False
v['final_uplink_delivery_20261119']={'completed':True,'report':'audit_resync_20261114/timing/ul_profile_delivery_20261119/final-report.json',
    'receiver_scale_adapter_sha256':'2f48671646ebc11118857f57bac33eb0193240b1405307e0f47ae0476e14b32c',
    'backup_after_this_snapshot_pending':True}
p.write_text(json.dumps(v,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
print(json.dumps({'updated_existing_docs':3,'RF_state':'off','selected_profile':'robot_upload_dl5ul4_rx8','failed254_preserved':True}))
