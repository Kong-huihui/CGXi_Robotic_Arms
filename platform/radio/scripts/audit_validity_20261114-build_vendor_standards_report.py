"""Build a sanitized, reproducible local evidence/standards audit. No SSH/RF."""
import datetime
import hashlib
import json
import re
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def digest(name):
    p = ROOT / name
    return {"path": name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "bytes": p.stat().st_size}


primary = read("audit_validity_20261114/vendor_primary_sources.json")


def citation(key, clauses):
    d = primary[key]
    return {"source": key, "url": d["url"], "clauses": clauses, "sha256": d.get("sha256")}


final = read("audit_vendor_rf/long170_final_observer_report.json")
gnb = read("private_snapshots/recent/long170/gnb/manifest.json")
ue = read("private_snapshots/recent/long170/ue/manifest.json")
ue_log = (ROOT / "private_snapshots/recent/long170/ue/radio.log").read_text(errors="replace")
cap_match = re.search(r"<UE-NR-Capability>.*?</UE-NR-Capability>", ue_log, re.S)
assert cap_match
cap = ET.fromstring(cap_match.group(0))


def val(node, tag):
    e = node.find(".//" + tag)
    if e is None:
        return None
    if len(e):
        return list(e)[0].tag
    return (e.text or "").strip()


caps = []
for n, e in enumerate(cap.findall(".//FeatureSetDownlinkPerCC"), 1):
    bw = e.find("supportedBandwidthDL")
    caps.append({"feature_set_per_cc_id": n,
                 "scs": val(e, "supportedSubcarrierSpacingDL"),
                 "bandwidth": list(bw.iter())[-1].tag if bw is not None else None,
                 "maximum_layers": val(e, "maxNumberMIMO-LayersPDSCH"),
                 "modulation": val(e, "supportedModulationOrderDL")})
assert caps and any(x["bandwidth"] == "mhz100" and x["scs"] == "kHz30" for x in caps)

actual_tags = {}
for tag in ["dl-UL-TransmissionPeriodicity", "nrofDownlinkSlots", "nrofDownlinkSymbols",
            "nrofUplinkSlots", "nrofUplinkSymbols", "carrierBandwidth", "cipheringAlgorithm",
            "integrityProtAlgorithm", "integrityProtection", "cipheringDisabled"]:
    values = [re.sub(r"\s+", " ", m.group(1)).strip()
              for m in re.finditer(r"<" + tag + r">(.*?)</" + tag + r">", ue_log, re.S)]
    actual_tags[tag] = {"records": len(values), "unique_values": sorted(set(values))}
assert actual_tags["cipheringAlgorithm"]["unique_values"] == ["<nea2/>"]
assert actual_tags["integrityProtAlgorithm"]["unique_values"] == ["<nia2/>"]
assert actual_tags["integrityProtection"]["records"] == 0
assert actual_tags["cipheringDisabled"]["records"] == 0

topology = read("audit_vendor_rf/historical_runtime_topology_report.json")
history = []
for x in topology["actual_tcp_downlink_measurements"]:
    # File names are resolved only under the already-collected historical directory.
    matches = list((ROOT / "evidence/supplier-20261103").rglob("*" + x["case"] + "*client*.json"))
    if not matches:
        matches = list((ROOT / "evidence/supplier-20261103" / x["case"]).glob("client.json"))
    if len(matches) != 1:
        # The retained files use a flat hyphen-separated case name on some checkouts.
        matches = [p for p in (ROOT / "evidence/supplier-20261103").rglob("*.json")
                   if x["case"].replace("_", "-") in p.as_posix() and "client" in p.name]
    if len(matches) != 1:
        raise RuntimeError((x["case"], [p.as_posix() for p in matches]))
    p = matches[0]
    d = json.loads(p.read_text())
    t = d["start"]["test_start"]
    assert t["protocol"] == "TCP" and t["num_streams"] == 1 and t["reverse"] == 1
    assert d["end"]["sender_tcp_congestion"] == "cubic"
    history.append({**x, "test_start": t,
                    "sender_tcp_congestion": d["end"]["sender_tcp_congestion"],
                    "receiver_tcp_congestion": d["end"]["receiver_tcp_congestion"],
                    "receiver": d["end"]["sum_received"],
                    "sender_retransmits": d["end"]["sum_sent"]["retransmits"],
                    "original_client": digest(p.relative_to(ROOT).as_posix())})

matrix = [
    {
        "topic": "RLC AM 超时后选择最高尚未确认 SN",
        "classification": "规范允许范围内的实现策略；不是新增空口协议或放弃重传",
        "normative": "TS38.322 §5.3.3.4 permits highest submitted or any unacknowledged SDU after the specified poll-expiry eligibility condition, with a poll. §7.1 requires modular SN comparisons. The old head policy is also permitted.",
        "references": [citation("rlc38_322", ["5.3.3.2", "5.3.3.3", "5.3.3.4", "5.3.4", "7.1"])],
        "implementation": "仅 gNB AM 发送实体，在原有合格的 t-PollRetransmit 超时分支按 TX_Next_Ack 模序选 wait_list 中最高未确认 SN，迁移该 SN 全部等待分段。最高 outstanding 不一定等于已被 ACK 的最高 submitted，因此主要依赖 any-unacknowledged 允许项。45ms 定时器、P bit、POLL_SN、STATUS 编解码、maxRetx、接收端及载荷内容保持原逻辑。开关作用于该 gNB 进程所有 AM，包括 SRB。",
        "evidence": ["audit_vendor_rf/rlc_poll_candidate/audit-report.json", "audit_vendor_rf/rlc_poll_candidate/candidate_v2/nr_rlc_entity_am.c", "private_snapshots/recent/long170/gnb/rlc-poll-verification.json"],
        "code_sha256": "c7e79155c61ef553df607765331eea2de2ba0dc13ea71732838fcef20a82e8e4",
        "validation": "原版、candidate OFF、ON 各402项状态机/链表/12与18bit wrap/分段/计数测试，ASan+UBSan+leak 检查通过。真实RLC编解码尾丢失模型400 SDU：原版/OFF18.447秒，ON96ms；跨wrap分段144ms。这是规定输入/授权速率的RLC模型时间，不是空口或应用实测恢复时延。",
        "limits": "long170 gate 证明初始化 ON、实际映射 main 与进程身份；没有逐次 timeout 选 SN 记录。因此长期吞吐与慢尾消失支持机制假设，不能证明所有改善均由该策略导致，也不能称修复了供应商违反3GPP的行为。",
        "strength": "A: 当前部署/模式；B: 离线受控机制；C: 现场独立因果归属"
    },
    {
        "topic": "PDCP t-Reordering 100/200ms",
        "classification": "标准 RRC 可配置枚举；当前正式测量为100ms，200ms仅单独探索",
        "normative": "TS38.331 PDCP-Config includes ms100 and ms200. TS38.323 §5.2.2.1 handles old/duplicate COUNT and reordering; §5.2.2.2 advances delivery after expiry; §5.2.2.3 handles configured timer changes.",
        "references": [citation("rrc38_331", ["6.3.2 PDCP-Config, pp237-239"]), citation("pdcp38_323", ["5.2.2.1", "5.2.2.2", "5.2.2.3"])],
        "implementation": "通过真实注册的顶层 pdcp.drb 配置生成 RRC，不写无效字段。UE 收到 DRB1 的 t-Reordering=100ms/200ms 后按本case日志/PID/start_ticks gate。RLC AM 的45/15/15ms及加密配置未随200ms试验改变。",
        "evidence": ["pdcp_reordering_config.py", "audit_vendor_rf/bearer_reordering_audit.json", "audit_vendor_rf/pdcp_reordering_helper_delivery.json", "private_snapshots/recent/long170/ue/pdcp-verification.json", "audit_vendor_rf/pdcp172_pre_measure_failure.json"],
        "result": "173明确100ms：109.732Mbps/60s/2197 TCP重传；174明确200ms：117.061Mbps/180s/6876重传。172在PDU/DRB gate之前控制回执超时退出，无测速，不算200ms吞吐失败。",
        "limits": "100ms为本OAI默认/所选实验值，不是3GPP统一强制值。200ms可多等待缺口、减少部分迟到丢弃，也会增加队头等待；不是端到端200ms上限或无损保证。173/174时长及空口错误强度不同，不能把吞吐差全归200ms。",
        "strength": "A: 收到的RRC配置；B:单次性能观察；C: 因果/通用最优值"
    },
    {
        "topic": "MCS表、cap19、64QAM与链路自适应",
        "classification": "使用标准调制编码表；自适应边界和BLER阈值为实现/实验策略",
        "normative": "TS38.214 §5.1.3.1 Table5.1.3.1-1 maps MCS19/20/21/28 to Qm6 and R=517/567/616/948 over1024. OAI table index0 means that table; cap19 only limits scheduler choices.",
        "references": [citation("phy38_214", ["5.1.3.1", "Table5.1.3.1-1, p36"])],
        "implementation": "当前 force_256qam_off=1，实际table0，新传MCS上限19。HARQ重传保留原MCS/TBS，未强制ACK、未关HARQ或CRC。own/vendor默认min0/max28、BLER EMA .9/.1、目标.05/.15、约100ms更新、HARQ最多4轮数值逻辑相同；并非以SINR偏置实现的OLLA。",
        "evidence": ["audit_vendor_rf/link_adaptation_cap20_audit.json", "audit_vendor_rf/historical_mcs_table_audit.json", "audit_harq_link/long170-summary.json"],
        "historical": "历史222条保留MAC记录全为table0；重负载相邻记录MCS28为主，因此200Mbps没有证据依赖256QAM。force256未禁用不代表实际使用了256QAM。",
        "limits": "MCS28与19目标频谱效率比约1.83，只能解释资源效率差异的可能量级；不同TB/调度/重传/空口不允许直接预测吞吐。历史PUCCH SNR是UL，不是UE DL SINR。",
        "strength": "A: 当前配置/trace；B:历史MAC摘要；C:历史逐包窗口/性能归因"
    },
    {
        "topic": "单层与 UE 能力声明",
        "classification": "实际测试工作点与宣告能力上限必须分开",
        "normative": "TS38.331 §6.3.3 FeatureSetDownlinkPerCC describes supported SCS, bandwidth, maximum PDSCH layers and modulation. A lower configured operating point does not itself validate every advertised capability.",
        "references": [citation("rrc38_331", ["6.3.3 FeatureSetDownlinkPerCC, pp351-352"])],
        "implementation": "当前实际1TX/1RX与单层PDSCH；历史运行日志也1TX/1RX、PDSCH ports1/1/1，排除把200Mbps解释为2层的假设。历史缺逐TB nrOfLayers字段，表述为运行拓扑支持单层。",
        "capability_observation": "long170启动使用uecap_ports1.xml，但收到/打印的UE-NR-Capability含n78、DL qam256以及2/4层上限的feature sets，包含30kHz/100MHz。文件名ports1不证明所有DL声明都是单层。",
        "evidence": ["audit_vendor_rf/historical_runtime_topology_report.json", "private_snapshots/recent/long170/ue/manifest.json", "private_snapshots/recent/long170/ue/radio.log"],
        "limits": "本次单层64QAM运行低于宣告上限，不形成工作点矛盾；也未证明这台物理SISO测试装置真的支持所有256QAM/2或4层能力。不能宣传完成全UE能力一致性验证。",
        "strength": "A:当前实际XML/拓扑；B:历史拓扑；D:未测试能力真实性"
    },
    {
        "topic": "频点、带宽和TDD",
        "classification": "带宽/TDD与栅格可解释，但当前100MHz频道带边放置存在具体符合性缺陷",
        "normative": "TS38.104 §5.2 Table5.2-1 places n78 in3300–3800MHz TDD; §5.3.2 Table5.3.2-1 lists273 RB for100MHz/30kHz. TS38.331 TDD-UL-DL-Pattern defines periodicity and slot/symbol fields.",
        "references": [citation("rf38_104", ["5.2 Table5.2-1, p38", "5.3.2 Table5.3.2-1, p40"]), citation("rrc38_331", ["6.3.2 TDD-UL-DL-ConfigCommon/TDD-UL-DL-Pattern, pp335-336"])],
        "implementation": "当前配置中心3349380000Hz，273PRB、mu1/30kHz、100MHz、122.88Msps。实际UE SIB/RRC每5ms为7个全DL槽、6DL+4guard+4UL混合槽、2个全UL槽。启动8DL/3UL计数将混合槽计入两边，不是11个完整槽。",
        "historical": "Nov3日志有相同273PRB/mu1/采样率、8DL/3UL且每帧2周期；现存供应商配置7/6/2/4。历史完整临时run.conf缺失，精确mixed字段只能作关联推断，不能拿今天文件当当日实录。",
        "limits": "专项核查确认：100MHz频道下边3299.38MHz越过n78下界3300MHz 620kHz，不能用98.28MHz资源跨度落带内代替频道合法性。TS38.101-1 Table5.4.2.3-1 NOTE1及845kHz最小guard的计算见vendor_channel_placement.json。仅把ARFCN623292归入n78栅格不足以通过该要求。除此之外仍缺功率/谱/EVM/ACLR/绝对频误测量。",
        "strength": "A:实际参数；明确带边配置缺陷；B/C:历史关联；D:完整校准RF符合性"
    },
    {
        "topic": "NEA2/NIA2、DRB加密与完整性",
        "classification": "标准算法选择与实际安全配置；不可混同PHY CRC和密码学完整性",
        "normative": "TS33.501 §6.6.2 distinguishes per-DRB user-plane ciphering and integrity indications. AnnexD.2.1.3 defines NEA2. Selecting NIA2 for AS security is not evidence that DRB user-plane integrity was enabled.",
        "references": [citation("security33_501", ["6.6.2, pp74-75", "D.2.1.3, p246"])],
        "implementation": "long170 gNB选ciphering2/integrity2，UE实际XML nea2/nia2；DRB未见integrityProtection，也未见cipheringDisabled。结合现有PDCP路径可报告NEA2选择且DRB ciphering未被禁用，不报告DRB MAC-I完整性已开启。",
        "evidence": ["private_snapshots/recent/long170/gnb/radio.log", "private_snapshots/recent/long170/ue/radio.log", "audit_vendor_rf/bearer_reordering_audit.json"],
        "historical": "供应商现存配置偏好NEA0，但Nov3 200Mbps当时选中的算法和完整安全配置缺直接日志；不能由今日配置倒推。旧X310 NEA0/NIA2与另一次NEA2实验属于不同平台/版本，不是该供应商200Mbps的密钥或加密证据。",
        "limits": "未做密码算法已知答案测试、空口密文独立验证或安全认证。论文不得写全程未加密/加密必定解释全部速差，也不能把NIA2等同DRB完整性。",
        "strength": "A:当前协商/配置证据；C:路径行为；D:历史选中算法/密码合规认证"
    },
    {
        "topic": "CRC、LDPC与HARQ真实性",
        "classification": "保留译码判定的研究实现；局部测试与运行trace，不是全协议形式证明",
        "normative": "TS38.212 §7.2.1–.3 specifies DL-SCH TB CRC, LDPC base-graph selection and segmentation. TS38.321 §5.3.2.1–.2 covers HARQ entities/processes, new transmissions, soft combining and delivery of successfully decoded TBs.",
        "references": [citation("coding38_212", ["7.2.1", "7.2.2", "7.2.3"]), citation("mac38_321", ["5.3.2.1", "5.3.2.2"])],
        "implementation": "HARQ5处只读trace在真实decode join/反馈处理处读取CRC/ready/ACK；新LLR可选shift分支在最终验证为0，原pack路径，已映射LDPC SHA已记录。没有用固定ACK替代CRC的变更。",
        "evidence": ["audit_harq_link/design-and-deployment.json", "audit_harq_link/deployment-gnb.json", "audit_harq_link/deployment-ue.json", "audit_harq_link/ldpc_input_shift/ldpc-input-shift.patch", "audit_harq_link/ldpc_input_shift/completion-summary.json", "audit_harq_link/long170-summary.json"],
        "observed": "long170稀疏采样42903个RV0链，184真实CRC失败；181个失败正确反馈NACK；另94个成功译码发生反馈路径失败。该正反实例不支持所有TB被伪造通过的说法。",
        "limits": "采样不覆盖每个TB，不是全LDPC测试套件或全代码形式证明。CRC非密码完整性；iperf接收字节也不是独立端到端随机内容哈希。不能宣传零错误/零重传/URLLC。",
        "strength": "A:部署与采样反例；B:局部ASan/pack验证；D:全代码/认证/完整逐包内容验证"
    },
    {
        "topic": "TCP BBR/CUBIC和用户面测速",
        "classification": "合法的端系统传输算法实验变量；不属于修改NR空口协议",
        "normative": "RFC9438 specifies CUBIC. Linux v6.8 tcp_bbr.c provides the examined BBR implementation and its ProbeRTT behavior. Socket state, rather than a system default, identifies the tested connection's congestion control.",
        "references": [citation("cubic_rfc9438", ["4", "4.6", "4.7"]), citation("linux6_8_bbr", ["bbr_check_probe_rtt_done", "bbr_update_min_rtt", "bbr_cwnd_min_target"])],
        "implementation": "历史194.09/200.98Mbps原始JSON是单流TCP CUBIC/反向DL/30s/omit0；最终112.0578Mbps是单流TCP BBR/1200s/omit0。双方是实际应用接收端sum_received，不是UDP offered或发送端缓存统计。",
        "evidence": ["evidence/long170-tcp/client.json", "evidence/long170-tcp/server.json", "audit_vendor_rf/long170_final_observer_report.json", "audit_vendor_rf/tcp-bbr-installed-uapi-check.json"],
        "limits": "两端TCP算法、测试时长、空口时刻和部分配置不同，所以不能把两个数字当完全同条件gNB/UE实现性能排名。当前1Hz CC_INFO的ProbeRTT为gain proxy，不能读取/断言每个内部状态转换。上游6.8源码不等于逐字节验证本机发行版内核。",
        "strength": "A:实际socket/JSON与接收bytes；C:历史与当前因果比较"
    },
    {
        "topic": "数字幅度、饱和、调频与驱动时序",
        "classification": "需披露的底层实现与数值工作点；不自动改变标准调制定义，也不自动证明RF质量",
        "normative": "BS RF frequency error and modulation quality have separate measurement requirements in TS38.104 §6.5.1–.2; unwanted emissions are in §6.6. UE EVM requirements are in TS38.101-1 §6.4.2.1.",
        "references": [citation("rf38_104", ["6.5.1", "6.5.2", "6.6"]), citation("ue_rf38_101_1", ["6.4.2.1, p593"] )],
        "implementation": "实际vendor/own gNB均AMP_SHIFT9、QAM常量及PDSCH/DMRS/IFFT缩放相符；正常TX使用独立runtime TX_AMP。历史backoff36/TX_AMP519与当前26/1642不同。native适配器int16左移4可wrap，当前乘16带signed saturation且不就地改OAI输入；超出[-2048,2047]时非逐IQ等价。",
        "current": "当前UE固定RX算术shift1、AMP11、软件连续FO补偿1、native8迭代/LDPC额外shift0，硬件状态barrier回读nominal3349380000Hz/rate1/RXgain30/TXatt0/trigger31。UEpaired TX layout与时间戳epoch适配保持可回滚；gNBpacketlead64，SISO copy只减少unused通道内存工作，不降低固定wire/DMA包率。",
        "historical": "历史UE请求RXgain30、fo-compensation开启，cont-fo-comp未传且native默认0；native set_freq stub/控制队列不能由日志打印当作硬件已生效。当前可靠控制ACK代表观察到目标寄存器字段，未证明校准后真实模拟LO/PA/EVM。",
        "evidence": ["audit_vendor_rf/gnb_amp_shift_binary_audit.json", "audit_vendor_rf/native_adapter_scaling_comparison.json", "audit_vendor_rf/amplitude_headroom_current.json", "audit_vendor_rf/ue_control_delivery.json", "audit_vendor_rf/ue_paired_reliable_compatibility.json", "private_snapshots/recent/long170/ue/control-verification.json"],
        "limits": "有限DFT向量相同不是所有波形等价。无校准功率、EVM、ACLR、带外谱、绝对频率/时间误差测量；数字clip计数也不能直接换算天线端EVM或断言PA非线性。",
        "strength": "A:代码/二进制/实际控制记录；B:有限数值测试；D:射频符合性"
    },
    {
        "topic": "学术实验结论与正式一致性认证边界",
        "classification": "允许发表具有限定条件的原型实测；本报告不作商用认证要求或认证宣告",
        "normative": "TS38.141-1 defines conducted BS conformance tests, separate from application goodput measurements. RF requirements and protocol behavior require their applicable measurements/tests, not inference from successful registration alone.",
        "references": [citation("bs_conformance38_141_1", ["1 Scope", "6 transmitter tests", "7 receiver tests"]), {"url": "https://portal.etsi.org/Services/Centre-for-Testing-Interoperability/ETSI-Approach/Conformance", "clauses": ["ETSI conformance testing approach"]}],
        "allowed": "可作为OAI派生、SDR/专有光口传输、NR SA实验平台报告代码、配置、接收端吞吐、时延/错误/局限与可重复性。没有商用认证并不妨碍诚实发表原型研究。",
        "not_established": "未完成BS/UE RF及协议一致性套件、全能力验证、全频段/温度/功率/信道条件测试，未获得本轮相关认证。不得称3GPP certified、运营商商用等效、零误码或对所有场景持续保证100Mbps。",
        "strength": "明确实验适用范围；不对发表资格或认证义务作法律判断"
    }
]

evidence_files = [
    "evidence/long170-tcp/client.json", "evidence/long170-tcp/server.json", "evidence/long170-tcp/result.json",
    "evidence/long170-tcp/receiver-windows.json", "evidence/long170-control/outcome.json",
    "private_snapshots/recent/long170/gnb/manifest.json", "private_snapshots/recent/long170/ue/manifest.json",
    "private_snapshots/recent/long170/gnb/radio.log", "private_snapshots/recent/long170/ue/radio.log",
    "private_snapshots/recent/long170/ue/control-verification.json", "private_snapshots/recent/long170/ue/pdcp-verification.json",
    "audit_vendor_rf/long170_final_observer_report.json", "audit_vendor_rf/historical_runtime_topology_report.json",
    "audit_vendor_rf/historical_runtime_topology_source_manifest.json", "audit_vendor_rf/historical_mcs_table_audit.json",
    "audit_vendor_rf/rlc_poll_candidate/audit-report.json", "audit_vendor_rf/rlc_poll_candidate/candidate_v2/nr_rlc_entity_am.c",
    "audit_vendor_rf/gnb_amp_shift_binary_audit.json", "audit_vendor_rf/native_adapter_scaling_comparison.json",
    "audit_vendor_rf/link_adaptation_cap20_audit.json", "audit_vendor_rf/bearer_reordering_audit.json",
    "audit_harq_link/design-and-deployment.json", "audit_harq_link/deployment-gnb.json", "audit_harq_link/deployment-ue.json",
    "audit_harq_link/ldpc_input_shift/ldpc-input-shift.patch", "audit_harq_link/ldpc_input_shift/completion-summary.json",
    "pdcp_reordering_config.py", "audit_vendor_rf/ue_control_delivery.json", "audit_vendor_rf/ue_paired_reliable_compatibility.json",
]
for m in matrix:
    evidence_files += [p for p in m.get("evidence", []) if p not in evidence_files]
file_manifest = [digest(p) for p in evidence_files if (ROOT / p).is_file()]
missing = [p for p in evidence_files if not (ROOT / p).is_file()]

report = {
    "schema": 1,
    "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "scope": "当前long170与供应商Nov3历史用户面结果的规范/真实性/可发表性审计；仅本地缓存、官方网页，无RF、SSH、生产文件或配置改动。",
    "status": "可支持有边界的实验性能与实现优化论述；发现当前100MHz频道带边越界620kHz的具体配置问题，不能宣告全套3GPP一致性或恢复200Mbps。",
    "source_version_policy": "引用明确版本的ETSI公开3GPP规范解释已审查行为；混用Rel15/17/18文档只为这些既有条款，不表示本fork完整实现任何Release或通过该Release认证。",
    "evidence_grades": {"A": "与本case进程/日志/文件SHA绑定的实际记录", "B": "保留历史运行/测试摘要或限定输入的受控试验", "C": "源码/配置关联推断或未隔离的因果解释", "D": "现证据未建立，不作肯定或否定宣告"},
    "current_run": {"receiver": final["receiver"], "receiver_windows": final["receiver_windows"], "cleanup": final["cleanup"],
                    "actual_runtime_files": {"gnb": gnb["files"], "ue": ue["files"]},
                    "RRC_sanitized_fields": actual_tags,
                    "UE_capability_sanitized": {"command_file": "ran/targets/PROJECTS/GENERIC-NR-5GC/CONF/uecap_ports1.xml", "runtime_XML_sha256": hashlib.sha256(cap_match.group(0).encode()).hexdigest(), "bands": sorted(set(e.text.strip() for e in cap.findall('.//bandNR'))), "downlink_per_cc": caps, "limit": "XML文本哈希不是未抓取原uecap文件的哈希；只导出不含NAS/SIM信息的能力字段。"},
                    "residuals": {"tcp_retransmits": 13941, "sampled_RV0_crc_fail": 184, "sampled_RV0_total": 42903, "success_decode_feedback_fail": 94, "pdcp_late": 13930, "gnb_imissed": 1447849, "ue_active_port_imissed": 0, "GTP_socket_drop_delta": 0, "short_RTO_observed": True},
                    "observer_limits": "1Hz只读观测，覆盖本机发起measure后约1.465–1199.918s，时间轴通过一次往返校正；不能覆盖每个包/内部状态，也不能把startup/end亚秒边缘称为完全观测。",
                    "causal_limit": "没有RLC逐timeout选SN执行trace。配置与20min成功均可信，但不能声称单一优化独立导致全部增益。"},
    "historical_supplier": {
        "actual_tests": history,
        "topology": topology["topology"],
        "user_plane_evidence": "UE iperf绑定192.169.0.3，经oaitun_ue1路由向UPF容器192.169.0.1请求-R；双端JSON sum_received为应用接收bytes，P1。支持真实NR用户面下行，不是UDP offered load或管理口测速。",
        "metadata_caveat": "meta通用rate字段100M不等于TCP限速：实际命令未传-b；报告以接收端bytes/seconds计算，不能用该冗余字段认定记录虚假。",
        "runtime_association": "运行摘要与Nov3测试同目录保存，日志显示table0、MCS28、单TX/单RX、100MHz；无逐包时间戳和当时完整run.conf/映射二进制SHA，不把每一统计行强配到某一测速秒。",
        "security": "当时selected NEA/NIA缺直接记录；现存NEA0配置或其他X310实验不能补作当时事实。",
        "not_explained_by": ["未发现200Mbps依赖2层MIMO的证据，实际拓扑为SISO", "实际table0不支持256QAM解释", "P1排除将并行流总和误写单流", "反向TCP接收结果排除把UDP120/200M offered load当goodput"],
        "unresolved": ["同host/PCIe/驱动/实际RF增益与频偏状态未做完全匹配恢复", "历史runtime配置和二进制哈希封存不完整", "没有同期校准RF/原始IQ/CQI/逐TB层数/抓包可重算", "缺独立第三方证据链；不构成数字取证认证"],
        "authenticity_conclusion": "现有正向证据支持历史194.09/200.98Mbps为真实单流TCP下行用户面实验结果。未发现未披露绕过CRC/HARQ、假包或伪造throughput的证据；证据缺口也不允许保证绝无其他配置/实现差异。不得定性供应商作弊。",
        "comparison_limit": "历史CUBIC30s/MCS28/backoff36与当前BBR1200s/cap19/backoff26不是严格同条件性能比较；当前112Mbps不能写已恢复供应商200Mbps。"
    },
    "normative_matrix": matrix,
    "channel_placement_correction": {"report": "audit_validity_20261114/vendor_channel_placement.json", "confirmed_issue": "long170名义中心3349.38MHz的100MHz频道下边3299.38MHz，不满足n78带边要求；不是仅未做认证。", "planned_candidate": "PointA及SSB ARFCN均+96，中心+1.44MHz至3350.82MHz；SSB GSCN7741→7742，频道下边3300.82MHz。仍待独立新case验证，未改写旧结果。", "publication_effect": "旧112/200结果可作为当时实际实验结果保存并披露配置缺陷，不能作符合n78所有频道要求的实证；修正后重测须单独标版本/配置/时间。"},
    "paper_can_claim": [
        "在披露的单层NR SA实验配置（宣告n78、100MHz/30kHz/TDD，旧频道带边缺陷必须另列）和现场天线条件下，使用OAI派生协议栈、专有光口SDR驱动及所列主机资源，单流BBR TCP下行应用接收端1200.000732s平均112.057754Mbps。",
        "本轮20个不重叠60s窗口均高于100Mbps，最低106.080928Mbps；按已定义滑动60个接收interval算法最差104.403584Mbps。范围限定该20分钟测量及所列版本。",
        "RLC最高尚未确认SN轮询重传策略属于38.322允许选择；受控RLC状态机模型表现为批量尾丢失恢复更快，现场结果与机制一致但未建立独立唯一因果。",
        "保留真实CRC/LDPC/HARQ判定，采样同时见成功、失败与NACK/反馈失败；如实报告TCP13941重传、PDCP13930迟到、短RTO和底层计数缺包。",
        "当前选择NEA2/NIA2，DRB ciphering未禁用；不宣称DRB用户面完整性已开启。",
        "供应商历史两次30s单流CUBIC TCP下行接收194.09/200.98Mbps为历史参考，声明其实际安全配置/完整binary封存等证据缺失和测试时长差异。",
        "发表原型实验与提出实现优化不要求先取得商用认证；论文需完整说明实现、测量方法、差异与未验证范围。"
    ],
    "paper_must_not_claim": [
        "3GPP certified、全Release一致性验证通过、可直接等同商用运营商基站/UE",
        "已经恢复200Mbps，或任何未来时间/任意场景都保证100Mbps",
        "所有旧实现/供应商head选择违反RLC规范，或新RLC策略是3GPP唯一合法选项",
        "所有增益均由RLC/PDCP/软件FO某单一因素造成，或当前已经彻底找出全部速率差根因",
        "200ms定时器必定优于100ms，或200ms提供端到端最大时延保证",
        "NIA2代表DRB用户面完整性，PHY CRC等同密码认证，iperf字节计数等于全内容随机哈希验证",
        "历史200Mbps一定关闭加密/一定开2层或256QAM/一定用并行TCP",
        "供应商伪造测速或绕过协议；或反过来保证完全不存在未记录的实现/配置差异",
        "能力文件名ports1证明UE只宣告一层，或本次已验证所有256QAM/2层/4层能力",
        "ARFCN623292在n78表内或98.28MHz资源跨度落带内，就代表中心3349.38MHz的100MHz频道合法；该频道下边越界620kHz必须披露并修正后重测",
        "RRC频点/TDD合法、接入成功或CRC成功足以证明射频EVM/ACLR/谱模板/绝对频率和时间误差通过",
        "零丢包、零重传、无RTO、URLLC时延或可靠性已验证"
    ],
    "fair_comparison_plan": [
        {"step": 1, "purpose": "封存可重复的实验单位", "details": "为own/reference/supplier每组封存源码commit+补丁+main/adapter/lower/DFT/LDPC/config SHA、实际maps和进程身份、接收RRC、安全算法和DRB cipher/integrity、硬件目标/回读。保留所有startup失败；显式标注预热/omit/重试，不静默挑最好一次。"},
        {"step": 2, "purpose": "匹配物理与主机条件", "details": "保持同射频盒/天线/RF口/位置/信道/带宽/TDD/SISO，记录校准功率或明确仅相同数字backoff而非相同天线功率。记录PCIe实际代际宽度、NIC固件/队列、CPU亲和/调度/频率、温度与背景负载。供应商主机回接目前不可做，则把主机平台归因保持未决。"},
        {"step": 3, "purpose": "先建立真正对称的协议栈对照", "details": "双方使用相同已验证current-I/O和可靠硬件状态gate、相同软件FO/pairedlayout/RX缩放/工作线程/迭代/安全配置/PDCP100。reference原PHY/DFT/LDPC需sealed SHA和ABI/mappedlibs gate，不可混装不兼容.so；能力声明与实际可用硬件需如实限定。"},
        {"step": 4, "purpose": "区分配置差异与实现收益", "details": "预注册逐因素ABBA或随机区组，至少3次独立重启重复：RLC OFF/ON（同binary）、BBR/CUBIC（同kernel）、PDCP100/200（相同ASN1日志开销）、cap19/28或无cap、own/reference PHY。每组都记录MCS/table/Qm/R/layers/TBS/PRB/HARQ/DTX和安全配置，保持未比较的因素不变。旧supplier nativeIO单列为整体系统对照，不能称只换PHY。"},
        {"step": 5, "purpose": "同时接续历史与验证稳定性", "details": "每组使用相同P1、方向、TCP算法、MSS、窗口/缓冲、时长、omit；30s只用于接续历史，另做匹配20min以上稳定试验并报告全部重复。主指标全窗口接收bytes/seconds，提供置信区间/每分钟/滑动窗、时延分位、retx、PDCP迟到和底层缺包，不能用瞬时峰值替换。"},
        {"step": 6, "purpose": "增强真实性证据而不夸大已有检查", "details": "绑定oaitun路由和UPF端点、双端JSON、socket inode/PID/start/maps；可加入带已知随机载荷的端到端内容SHA核验，以及限范围同步抓包和应用时戳，隐去SIM/NAS/认证材料。RLC新增有限真实timeout selected-SN trace后才能直接验证现场尾恢复选择；观测器开销需要OFF控制。"},
        {"step": 7, "purpose": "如需扩展到一致性结论，单列相应测试", "details": "按具体BS/UE类别、频段、功率和所声称能力选择适用38.104/38.101-1要求及38.141等测试方法，以校准仪器测EVM/ACLR/谱/频误/时间与接收性能，协议套件另行验证。此项是扩大结论范围所需证据，不是发表当前原型吞吐研究的前置门槛。"}
    ],
    "source_and_evidence_manifest": file_manifest,
    "not_present_local_evidence_paths": missing,
    "primary_manifest": "audit_validity_20261114/vendor_primary_sources.json",
    "privacy": "只保留版本、SHA、配置/计数和无认证字段的RRC摘要；完整radio.log/ASN1、原始PDF置private_snapshots，不拷入公开报告。"
}
(OUT / "vendor_standards_authenticity.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"written": "audit_validity_20261114/vendor_standards_authenticity.json", "matrix_rows": len(matrix), "evidence_files": len(file_manifest), "missing_evidence_paths": missing, "capability_feature_sets": len(caps), "historical_cc": [x["sender_tcp_congestion"] for x in history]}, ensure_ascii=False))
