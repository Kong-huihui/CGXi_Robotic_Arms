"""Local, whitelist-only comparison and capture/reset review."""
import hashlib,json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=Path(__file__).parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
rows=[]
for case in ['long170','recovery175','recovery176','newband177','narrow178']:
 p=ROOT/'private_snapshots/recent'/case/'gnb/radio.log'
 if not p.exists():continue
 s=p.read_text(errors='replace')
 board=re.search(r'ctrl_recv_first board=(\d+);.*?version=(\d+), (\d+); clk=(\d+);rate=(\d+)',s)
 states=[]
 for m in re.finditer(r'ctrl_recv: temp=(\d+); \d+,\d+; clc mode (\d+), freq=(\d+),(\d+); tx_att=([^;\n]+); rxGain=([^;\n]+); osc=(-?\d+); rate (\d+)',s):
  t,clock,tx,rx,att,gain,osc,rate=m.groups()
  a=[int(x) for x in re.findall(r'-?\d+',att)];g=[int(x) for x in re.findall(r'-?\d+',gain)]
  if len(a)!=8 or len(g)!=8:continue
  st=dict(clock=int(clock),tx_hz=int(tx),rx_hz=int(rx),tx_att=a,rx_gain=g,osc=int(osc),rate=int(rate))
  if st not in states:states.append(st)
 first=re.search(r'first slot 0: g_rcv_packs (\d+),\s*slot_id (\d+), timestamp (\d+)',s)
 row=dict(case=case,gnb_log_sha256=sha(p),board_fields=list(map(int,board.groups())) if board else None,
          complete_unique_reported_states=states,control_retries=s.count('CTRL_RETRY'),control_timeouts=s.count('CTRL_TIMEOUT'),
          first_sample=int(first[3]) if first else None,
          gnb_calibration_coefficients_observed=False,gnb_trigger_fields_observed=False)
 rows.append(row)

source=ROOT/'audit_timing/mbuf_reuse/current_source/dpdkrf_lib.c'
ue_source=ROOT/'private_snapshots/iq_probe_current_inputs/source/dpdkrf_lib.c'
ctrl=ROOT/'audit_vendor_rf/gnb_ctrl.c'
ue_header=ROOT/'private_snapshots/iq_probe_current_inputs/source/dpdkrf_lib.h'
limit=1<<43
wire_tests=[]
for sample in [6861619200000,limit-2048,limit,limit+2048,10883112960000]:
 seq=sample//2048*8
 encoded=seq.to_bytes(8,'little')
 assert int.from_bytes(encoded,'little')==seq
 wire_tests.append(dict(sample=sample,raw_8bank_sn=seq,wire_le_hex=encoded.hex(),sample_above_2_pow_43=sample>=limit))

report=dict(
 status='Pre-capture source/provenance review and compiled standalone candidate; no capture/reset performed by this agent.',
 current_probe=dict(executable='/home/kong/fix_oran/hardware_migration_20261113/private/iq-capture-current-v1/ue_iq_capture_current',
                    build_receipt='audit_validity_20261114/iq-capture-scratch-build.json',
                    mode='Unchanged lower60ec; zeroed TX rings, no UE upper-layer write, regular zero-IQ return packets',
                    channels=[0,1],logical_bank=0,sample_rate=122880000,samples_per_channel=4915200,duration_ms=40,
                    control='Existing reliable hardware-state barrier: fixed plan nominal LO, rate1, RXgain30x4, TXatt0x4, trigger31; no reset/calibration/flash/oscillator commands',
                    integrity='Existing exported atomic RX-generation tags bracket both bank0 memcpy operations. Before/after snapshots classify every960-sample packet. Mask accompanies raw samples; missing/stale/future/writing/changed never treated as genuine zero-IQ.',
                    exit_status={'0':'Completed5120packets allfresh','2':'Completed with invalid packet mask; diagnostic raw retained','other':'No accepted full capture; see failure log'},
                    bounds='25second internal alarm, external30second timeout recommended. EAL initialization only when explicitly run without --self-test. Two independent fixed plans only; working directory must be private unique case.',
                    limits=['Fresh host-ring provenance does not prove RF validity.', 'Zero-IQ return policy is not a measurement that the RF transmitter/LO leakage is off.', 'RF gain/LO/rate/trigger initialization is a control action; it must be orchestrated by root, not described as passive register observation.', '40ms spans only two20ms SSB periods; an ambient/no-gNB capture and same-config gNB-on capture help separate interference from gNB signal.']),
 old_tool_risks=[
  'run_iq_probe4.py automatically starts gNB, uses old deps/lib and old arbitrary legacy startup without the fixed legal plan, opens new UE SSH during RF, and can remove stale hugepage files. Do not reuse as-is.',
  'ue_iq_capture4.c hardcodes3349380000 and has no reliable control barrier or per-packet freshness. All4channels and bothbanks previously induced receive loss; contiguous read timestamps alone do not prove sample completeness.',
  'ue_iq_capture_banks.c validates a latest getCtrlMsg snapshot but not reliable request completion; toggles active banks in process and has no generation tags. Its copy overrun bound alone does not detect missing/duplicate packets.'
 ],
 gnb_state_comparison=rows,
 state_conclusion='Reported board/version/clock/rate/attenuation/gains/oscillator agree across long170 and subsequent failed access cases apart from intended LO changes. Current gNB logging omits calibration coefficients and trigger state, so their equality is not established. Host startup loopdelay0 log is printed before the later software delay93 assignment and is not evidence of changed effective delay.',
 timestamp_hypothesis=dict(samples_boundary=limit,seconds=limit/122880000,hours=limit/122880000/3600,
                           corresponding_raw_gnb_sn=1<<35,
                           current_gnb='uint64_t parameter; complete eight-byte little-endian raw SN at packet offset40; antenna fieldoffset36 and frame typeoffset56 are independent. No35-bit packing truncation is present in current host source.',
                           legacy_vendor='Native vendor source dpdk_dataPack argument is int and was corrected in owned migration. This old32-bit source issue is distinct from the proposed current43-bit sample/35-bit rawSN hardware boundary.',
                           ue='Different wire protocol: RX extracts48-bit packet number, TX sends low16bits. This cannot establish gNB FPGA comparator width.',
                           evidence_limit='No firmware RTL/register specification establishing the internal gNB TX comparator width has been found. Crossing the boundary is a testable hypothesis, not a proven root cause.',wire_roundtrip_checks=wire_tests),
 reset_and_trigger_source_semantics=dict(
   gnb='Vendor field comment rebootHw=0x69542918 requests hardware reboot. Current migration_request_rf_restart additionally guards an empty queue and board4/hw82605; sends once with no saveDefault/flash and excludes automatic retry. Request receipt is not proof of counter reset.',
   ue='Vendor header says rebootHw0x69542918 together with debugMode3824 reboots hardware. debugMode71stop,81restart,91calibrate are separate values. Reliable current command whitelist intentionally rejects these operations.',
   trigger='UE trigOutPara[0]31 disables trigger output;51 enables it. trigInMode encodes free-running0/external1/GPS2 under upper-byte51. Changing trigger is not documented as clearing packet/sample epoch. gNB has its own control encoding; do not transfer UE fields blindly.',
   prohibited_in_first_probe='No reset/reboot/flash/saveDefault/calibration/oscillator/PA-LNA toggles; first obtain preserved pre-reset IQ evidence.',
   reset_success_evidence='If parent later authorizes software RF restart, compare first real received rawSN/sampleepoch before/after in separate cases. A command ACK alone, host PID restart, zeroed host buffer or newly computed local epoch does not prove the FPGA counter restarted.',
   scope='These are vendor source comments/API encodings, not an independent published FPGA timing/reset guarantee.'),
 sources=[dict(path=str(p.relative_to(ROOT)),sha256=sha(p)) for p in [source,ue_source,ctrl,ue_header,ROOT/'ue_iq_capture4.c',ROOT/'ue_iq_capture_banks.c',ROOT/'run_iq_probe4.py',OUT/'ue_iq_capture_current.c']]
)
(OUT/'iq-probe-current-review.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'cases':len(rows),'wire_tests':len(wire_tests),'written':'audit_validity_20261114/iq-probe-current-review.json'}))
