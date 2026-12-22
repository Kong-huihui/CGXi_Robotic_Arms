"""Sanitized conclusion artifact; no RF, SSH, or source mutation."""
from pathlib import Path
import collections, hashlib, json, math, re

BASE=Path(__file__).resolve().parents[1]
PRIVATE=BASE/'private_snapshots/vendor_rf_state_20261116'
def read(p): return json.loads((BASE/p).read_text(encoding='utf-8'))
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
vendor={r:json.loads((PRIVATE/(r+'.json')).read_text(encoding='utf-8')) for r in ['vendor_gnb','vendor_ue']}
ue_logs=vendor['vendor_ue']['log_metrics'];gnb_logs=vendor['vendor_gnb']['log_metrics']
coef=collections.Counter(x for v in ue_logs.values() for x in v['coefficients'])
sources=[
 'audit_vendor_rf/rf_initialization_and_history_findings.json',
 'audit_vendor_rf/native_adapter_scaling_comparison.json',
 'audit_vendor_rf/amplitude_headroom_current.json',
 'audit_validity_20261114/ue-gnb-channel-mapping-audit.json',
 'audit_validity_20261114/receive-amplitude-findings.json',
 'audit_vendor_rf/gnb_amplitude_vendor_gnb/manifest.json',
 'audit_vendor_rf/gnb_amplitude_gnb/manifest.json',
 'audit_vendor_rf/historical_runtime_topology_source_manifest.json',
 'evidence/state181-state-control/result.json',
 'evidence/state192-state-control/result.json',
 'evidence/state193-gnb-state-control/result.json',
 'evidence/cal81-readonly.json',
 'evidence/own161-tcp/result.json','evidence/ref162-tcp/result.json',
 'private_snapshots/historical-runtime-20261103/ue_final_radio_summary.txt',
 'private_snapshots/historical-runtime-20261103/gnb_final_radio_summary.txt',
 'private_snapshots/historical-runtime-20261103/integrity_verification.json',
]
sources += [str(p.relative_to(BASE)).replace('\\','/') for p in PRIVATE.glob('*.json')]
report={
 'schema':1,'date':'2026-11-16','purpose':'Audit whether historical supplier throughput implies a missing persistent RF gain or hidden startup parameter',
 'scope':{'own_host_connections':0,'RF_operations':0,'production_changes':0,'supplier_read_only':True,
          'ongoing_case':'long202','long202_status':'In progress at parent handoff; no hourly result claimed here',
          'sensitive_raw_material':'No full shell history, credentials, NAS, SIM or authentication payload is emitted. Locally retained source and whitelist query responses remain private_snapshots.'},
 'conclusion':{
  'observed_hidden_gain_mismatch':False,
  'meaning':'No specific extra supplier RF gain, calibration coefficient, channel selection or samplerate setting has been demonstrated. This is not proof that all unobservable RF/FPGA state is equal.',
  'positive_new_evidence':['Sixteen retained supplier log files with coefficient readbacks show all four UE RX and TX coefficients 0x00007fff, matching current state192.',
    'The audited installed supplier lower libraries have no dynamic getenv/fopen/open symbol imports. Audited ordinary OAI initialization has no external calibration-file read or save-default call.',
    'Both supplier adapters currently resolve libdpdkrf.so to the audited /usr/local/lib copy; no RF-specific loader environment assignment was found in the inspected shell startup/history files.',
    'Supplier September gNB logs largely use TX_AMP1642/backoff26 already. Historical November TX_AMP519/backoff36 is not the only supplier configuration.'],
  'remaining_specific_gap':'Nov3 successful test retained selected radio logs and source-file hashes, but not complete RF control replies, ADC IQ, process environments or mapped library hashes. September/current-library evidence must not be relabeled as contemporaneous Nov3 state.'},
 'history_and_current_matrix':[
  {'field':'gNB L1 amplitude','Nov3_success':'TX_AMP519/backoff36 observed','supplier_September':'19 logs TX_AMP1642; one final September log519',
   'current':'TX_AMP1642/backoff26','interpretation':'1642/519=3.1638 in nominal IQ amplitude, approximately+10.0041dB. This is not measured radiated power or RF SNR.'},
  {'field':'UE active antenna and configured gain','Nov3_success':'Configured channel0, RX1/TX1, rx_gain30,tx_gain0 in preserved startup',
   'supplier_September':'Actual control replies RX[30,30,30,30],TXatt[0,0,0,0],PA/LNA[1,1,1,1] after initialization',
   'current':'state192 actual same gains/enables','limitation':'Nov3 configured gain is not a complete hardware state readback.'},
  {'field':'gNB active channel gain/attenuation','Nov3_success':'No retained full control reply',
   'supplier_September':'RX[0,10,10,10,10,10,10,10],TXatt same',
   'current':'state193 same','interpretation':'Channel0 is used; inactive-channel10 defaults do not establish a missing gain.'},
  {'field':'Samplerate','Nov3_success':'122.88Msps,FFT4096,273PRB runtime',
   'supplier_September':'UE dataRate1;gNB dataRate0 in fixed-eight-channel implementation',
   'current':'UE rate1;gNB same fixed protocol and sample rate','interpretation':'Native gNB does not invoke setDataRate in its executed startup. gNB status0 is not evidence of a missed rate1 command.'},
  {'field':'Coefficients','Nov3_success':'Not in retained selected logs',
   'supplier_September':'Four UE RX and TX complex coefficients all32767+j0 in14 explicitly dated September logs; two other retained logs also match',
   'current':'state192 UE all32767;state193 and cal81 gNB all32767 with timing0',
   'interpretation':'No observed hidden supplier digital coefficient boost. cal81 was read-only, not a calibration overwrite.'},
  {'field':'Hardware identity and firmware','Nov3_success':'Incomplete retained readback',
   'supplier_September':'UE board310103/hw0/FPGA20260309;gNB board82605/hw4/FPGA20260907',
   'current':'state192/state193 match these visible values','limitation':'Version values are not hashes of FPGA bitstreams or proof of internal calibration state.'},
  {'field':'Clock, oscillator and trigger','supplier_September':'UE clock1,osc-489;gNB clock0,osc0',
   'current':'Matches existing readbacks;UE external output trigger disabled31,period/width/offset0,input freerun0',
   'interpretation':'No evidence of lost external trigger gating or antenna switch. Trigger31 is not debugMode31 digital loopback.'},
  {'field':'Channel mapping','evidence':'Native disassembly, source and long170/NIC195 metadata in ue-gnb-channel-mapping-audit.json',
   'interpretation':'OAI channel0 -> UE bank0/channel0 with exchangeFlag0; gNB uses wire antenna index0. flags3 is burst-end, not antenna mask. No observed supplier channel1 selection.'},
  {'field':'Host amplitude scaling','supplier_installed_binary':'RX raw int16;TX in-place int16 shift4 with modulo wrap',
   'current':'RX_SHIFT1 multiplies IQ2 with int16 saturation;sync private copy adds x2;TX out-of-place x16 with signed saturation',
   'interpretation':'TX agrees for input[-2048,2047], not outside it. More nominal L1 amplitude does not prove better EVM. Current digital RX amplification does not improve physical SNR.'},
  {'field':'Adaptive analog gain','supplier_and_current':'trx_dpdkrf_set_gains stub does not call hardware gain setters',
   'interpretation':'PBCH adjust_rxgain:-18 is not proof that RF analog gain fell18dB.'},
 ],
 'numeric_checks':{
  'nominal_tx_amplitude_ratio':1642/519,'nominal_tx_amplitude_db':20*math.log10(1642/519),
  'retained_gnb_September_amp_counts':dict(collections.Counter(str(a) for n,v in gnb_logs.items() if '202609' in n for a in v['txamp'])),
  'retained_ue_coefficient_unique_values_and_file_counts':dict(coef),
  'retained_ue_RSRP_values':sorted(set(x for v in ue_logs.values() for x in v['pbch_rsrp'])),
  'RSRP_caution':'The union mixes old software/configurations. Even September same visible gain shows varied RSRP. It must not be converted into calibrated RF attenuation or compared directly against current differently scaled buffers.'},
 'persistent_state_scope':{
  'current_UE_get181_vs192':{'unchanged_fields':['debugMode0','radioKeepAlive300','rfCaliMode0','rate1','clock1','osc-489','RXgain30','TXatt0','PA/LNA1','coefficients32767'],
                          'changed_fields':['LO3349380000->3350820000','temperatures','hardware sample counter']},
  'operation_mode_incident':'Raw182 received valid, fresh packets with constant IQ. Following one normal51 submission (no ACK), raw184 became nonconstant with periodic PCI0 PSS/SSS. Temporal association supports operating-state sensitivity, not proof of a persistent gain mismatch or exact firmware root cause.',
  'important_limit':'debugMode0/rfCaliMode0 reply values lack documented decoded-state semantics. They must not be called normal mode, calibration off, or validated internal analog status solely from SET opcode comments.',
  'gNB_GET_gap':['rfCaliMode','deviceSleep','clockMode','dataRate','oscAutoAdjMode','complete temperature/trigger fields'],
  'gNB_GET_gap_reason':'state193 JSON omitted these fields, even though the known gNB PC_MSG_SET_HW reply structure contains them. Existing ordinary printf covers clock/rate but not all fields.',
  'standalone_tools':'Supplier UE linux_drv/main.c has a separate shellcmd=save branch which can persist defaults; ordinary OAI library startup does not call it. OAI_IF/main.c is a distinct test executable, not libdpdkrf initialization. No execution of a save/debug/calibrate mode was found in inspected history; absent history is not proof it never ran.',
  'host_cache':'Current supplier lower shared objects have no observed dynamic environment/file-open imports for calibration. Visible calibration/default storage is on hardware, not an identified missing host .ini file.'},
 'specific_followup_observations_not_executed':[
  {'priority':1,'name':'Read the full existing gNB GET reply before a subsequent authorized trial',
   'method':'Extend only the private GET observer serializer, retaining its identity/envelope guard and zero-IQ heartbeat, to include the currently omitted PC_MSG_SET_HW fields listed above. Record before and after the ordinary startup alongside full UE state. No SET/reset/flash/calibration call.',
   'prediction':'A repeated differing mode, timer or clock value would identify a concrete setting candidate. Identical values only close visible fields; undocumented internal chip gain/AGC/filter state remains unproven.'},
  {'priority':2,'name':'Measure the same generated SSB and raw received SSB on an unchanged software configuration',
   'method':'Reuse bounded preallocated capture design, not the disruptive periodic IQ statistics: capture one gNB post-x16 SSB window and UE pre-RX_SHIFT IQ with exact hardware timestamps; record gain/coefficients/modes, compute normalized PSS/SSS and PBCH residual power offline. Compare legal-center repeats with same waveform and same settings.',
   'prediction':'Constant generated IQ plus repeatably changed pre-scale received IQ localizes the change below the host waveform generator; equal pre-scale IQ plus changed fixed-point metrics localizes it to host scaling/measurement. This cannot reconstruct missing Nov3 raw IQ or certify calibrated RF power.'},
  {'priority':3,'name':'Retain a contemporaneous map/state manifest for any supplier-reference A/B',
   'method':'Use ABI-correct sealed reference adapter and same lower/current firmware settings, log actual maps/environment plus full readback, compare backoff at a fixed configuration only after capture headroom review. Existing own161/ref162 already failed to restore200 with current matched I/O.',
   'prediction':'A difference with the exact same received waveform or hardware state would implicate host PHY/numerics. Reusing the original executable name or git HEAD alone is insufficient.',
   'prior_result':'own16197.150Mbps versus reference-gNB16291.261Mbps, both60s; this does not support a simple new-gNB-PHY-only explanation.'},
 ],
 'not_recommended_from_this_evidence':['No blind gain increase, calibration sweep, saveDefault/flash, normal-mode retry, antenna remap or rate change. No assertion that supplier used hidden tricks, or that all possible hidden state has been excluded.'],
 'source_hashes':[{'path':p,'sha256':digest(BASE/p)} for p in sources],
 'native_library_hashes':{role:vendor[role]['native_lower']['sha256'] for role in vendor},
}
dest=BASE/'audit_validity_20261114/vendor-current-rf-state-difference-20261116.json'
dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'path':str(dest),'sha256':digest(dest),'source_files':len(sources),
                  'coef_file_count':coef,'no_own_SSH':True,'no_RF':True},ensure_ascii=False))
