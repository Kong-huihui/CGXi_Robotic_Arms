"""Summarize existing local evidence; no SSH, RF or production changes."""
from pathlib import Path
import hashlib,json,math,re

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
def load(name):return json.loads((ROOT/name).read_text())
def hash_(path):return hashlib.sha256(path.read_bytes()).hexdigest()
cases={c:load('audit_harq_link/'+c+'-compact-metrics.json') for c in ('amp197','long170')}
timing=load('audit_resync_20261114/timing/amp197-host-timing-analysis.json')
radio=ROOT/'private_snapshots/recent/amp197/gnb/radio.log';text=radio.read_text(errors='replace')
base=timing['gnb_origin_raw_sample'];start,end=timing['clock_mapping']['tcp_radio_window']
gaps=[]
for match in re.finditer(r'last=(\d+), cur=(\d+);',text):
    a,b=map(int,match.groups());relative=((b>>3)*2048-base)/122880000
    if a<b and start<=relative<=end:
        gaps.append({'missing_packets':b-a-1,'bank0_missing_packets':(b-1)//8-a//8})
rows={}
for case,j in cases.items():
    rows[case]={
        'MCS19_TBS_by_RV':[x for x in j['mcs_tbs_segments_rv'] if x['mcs']==19],
        'MCS18_full_TBS':[x for x in j['mcs_tbs_segments_rv'] if x['mcs']==18 and x['tbs_bits']==106576 and x['rv']==0],
        'MCS19_full_TBS_phase':[x for x in j['mcs_tbs_phase_rv0'] if x['mcs']==19 and x['tbs_bits']==118896],
        'TCP':j['tcp'],'sampled_MCS19_RV2':{
            'n':sum(x['n'] for x in j['mcs_tbs_segments_rv'] if x['mcs']==19 and x['rv']==2),
            'crc_fail':sum(x['crc_fail'] for x in j['mcs_tbs_segments_rv'] if x['mcs']==19 and x['rv']==2)}}
ideal=[]
for hz in (373,500,534,606):
    x=hz/30000;signal=(math.sin(math.pi*x)/(math.pi*x))**2
    ideal.append({'residual_hz':hz,'normalized_CFO':x,'ideal_constant_residual_ICI_SIR_dB':10*math.log10(signal/(1-signal))})
report={
 'status':'local_independent_review_not_a_single_factor_comparison','cases':rows,
 'code_rate':{'source':'audit_vendor_rf/link_adaptation_gnb/openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c',
   'table':0,'MCS18':{'Qm':6,'R_over_1024':466},'MCS19':{'Qm':6,'R_over_1024':517},
   'rate_increase_18_to_19_percent':100*(517/466-1),
   'interpretation':'Both are64QAM. A waterfall at10.94% higher code rate can arise from effective LLR/channel quality; it is not a modulation-order transition or proof of a coding bug.'},
 'printed_SN_censor':{'window_radio_seconds':[start,end],'parsed_events':len(gaps),
   'positive_missing_packets':sum(x['missing_packets'] for x in gaps),
   'bank0_missing_packets':sum(x['bank0_missing_packets'] for x in gaps),
   'bank0_sample_duration_ms':sum(x['bank0_missing_packets'] for x in gaps)*2048/122880000*1000,
   'max_printed_gap_packets':max(x['missing_packets'] for x in gaps),
   'telemetry_imissed_adjacent_window':cases['amp197']['transport_deltas']['radio']['gnb']['0']['imissed'],
   'limitation':'Log errors are capped per received-count reset. Positive parsed gaps account for only part of NIC loss, with slightly different window endpoints; unprinted periods cannot be certified intact.'},
 'CRC_vs_logged_loss_proximity':[x for x in timing['crc_vs_error_windows'] if x['mcs'] in (18,19) and x['window']=='within500ms'],
 'FO':{'shared_legacy_algorithm':'Own and vendor both use128-sample chunks and512-angle LUT; |initial CFO|<937.5Hz rounds legacy inter-chunk oscillator step to zero.',
   'initial_estimates_scope':'170=-534Hz,197 median=-494Hz/range-606..-373; both within same deadband. Runtime PBCH PI updates were not logged.',
   'candidate_scope':'Repairs accumulated phase within each call; DL symbol start phase and frequency estimator unchanged. Existing int sample_offset narrowing and low16 SIMD wrap retained.',
   'ideal_reference_not_measurement':ideal,
   'limitations':['Ideal constant-residual ICI is a scale reference, not an exact simulation of the old128-sample periodic waveform or measured EVM.',
                  'The same deadband in both cases cannot alone explain170 versus197 degradation.',
                  'Vendor Nov3 demonstrated hardware frequency retune; do not equate history containing cont_fo_comp2 with that measured baseline.']},
 'discriminating_tests_in_order':[
   {'test':'Same f249 main FO OFF then ON with all other parameters fixed',
    'readout':'Matched MCS/TBS/RV0 CRC and real TCP; transport loss, sync frequency estimate, feedback failures and late delivery also recorded.',
    'positive_inference':'ON improves matched CRC with unchanged transport => within-call phase error contributes; not proof all prior loss was CFO.',
    'negative_inference':'No change means retain OFF unless another operational reason; proceed to actual LLR replay.'},
   {'test':'Same real RV0 first_rx LLR replay with own and supplier decoder/rate-unmatch, matched original final CRC',
    'readout':'Reproduce online result first; only then compare complete decoder outputs and iterations on exactly the same captured input.',
    'positive_inference':'Supplier succeeds/own fails on reproducible input localizes decoder/quantization implementation.',
    'negative_inference':'Both fail same input supports upstream LLR quality issue, but is not a calibrated RF SINR measurement.'},
   {'test':'Current lower997d RX burst64->32->16, packetlead64 unchanged, no diagnostic hot path',
    'readout':'Actual runtime gate; TCP, matched CRC/feedback and NIC loss. Smaller limit sends early packet sooner only when backlog makes a large burst.',
    'positive_inference':'CRC gain without lower imissed still consistent with earlier TX submission rather than fewer RX drops.',
    'risk':'Higher PMD/control-loop call rate may increase CPU work and RX misses; no guaranteed gain.'}],
 'excluded_overclaims':['C13/C15 segment-boundary bug is not established; different TBS atMCS19 also fail, and139C13 previously allpassed.',
   '140 successful sampled MCS19 RV2 blocks are not140 paired retransmission rescues; sparse sampling may select different HARQ chains.',
   'UE RXfresh/NIC no drops does not prove gNB transmitted correct on-time IQ.',
   'PBCH digital RSRP and successful PUCCH SNR do not measure downlink PDSCH SINR.',
   'Raw sysfs800MHz cannot establish downclock; current APERF/MPERF root evidence confirms~5.5GHz P cores.',
   'PCIe payload accounting nearhalf each-direction ceiling does not exclude transient DMI/IMC/PCIe stalls, but does not support bandwidth arithmetic as the sole bottleneck.'],
 'provenance':{'gnb_log_sha256':hash_(radio),'analysis_source_sha256':hash_(Path(__file__))}}
(HERE/'mcs19-causal-review-20261116.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'report':str(HERE/'mcs19-causal-review-20261116.json'),'printed_SN':report['printed_SN_censor'],'ideal_500Hz':ideal[1]},indent=2))
