"""Sanitized local source-audit receipt; no host access or RF actions."""
from pathlib import Path
import hashlib,json
R=Path(__file__).resolve().parents[1]
def proof(path,lines):
    p=R/path
    return {'path':path,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'lines':lines}
base='private_snapshots/ul_receiver_source_20261116/'
report={
 'scope':'Read-only source analysis; one authorized gNB source fetch completed and closed. No UE SSH, production edits or RF actions.',
 'provenance':'audit_validity_20261114/ul-receiver-source-provenance-20261116.json',
 'main_sha256':'c797f8bf48e1a108627fc765f1d39b7e58df73d1cac9074d77a1a521598efb43',
 'observations':{
  '219':{'after5000_odd19_round0_ok':0,'after5000_odd19_round0_fail':2760,'first100_fail_rb_start':139,'rb_size':134,'mcs':0,'S':0,'L':13,'dmrs_mask':1057,'tbs_bytes':545,'grant_matches_receive':True,'scope':'Bounded failure metadata plus complete phase counters; not all grants captured individually.'},
  '220':{'after5000_odd19_round0_ok':2171,'after5000_odd19_round0_fail':369,'first100_fail_rb_start':12,'rb_size':123,'mcs':1,'tcp_mbps':62.1098,'scope':'Changing resource position mitigated the 100% odd19 failure, but adaptive MCS changed and total capacity did not recover.'}},
 'applicable_branch':{'BWP_start':0,'FFT':4096,'first_carrier_offset':2458,'layers':1,'dmrs_type':'Type1','dmrs_port':0,'transform_precoding':'disabled according to actual RRC and scheduler default','PTRS':'not configured in actual RRC/PDU construction'},
 'geometry':[],
 'source_findings':[
  {'conclusion':'No demonstrated >128-PRB truncation or nonzero rb_start mismatch in applicable UE and gNB mapping/extraction.', 'evidence':'UE scalar mapping and 48-byte RB memcpy; gNB start_re=(first_carrier+(rb_start+bwp_start)*12)%FFT, then contiguous extraction with explicit wrap. All three tested allocations stay entirely on one side of FFT wrap.'},
  {'conclusion':'UE and gNB Type1 gold offsets agree.', 'evidence':'UE (BWP+startRB)*6 complex reference offset; gNB re_offset=(BWP+startRB)*12 then /2. Right allocation offset834 plus804 pilots ends1638, exactly 273*6.'},
  {'conclusion':'134/123 prime-factor restrictions do not apply to current CP-OFDM.', 'evidence':'DFT/low-PAPR factor checks only execute with transform_precoding enabled, which current RRC/scheduler does not select.'},
  {'conclusion':'Receive SIMD buffers and unscrambling tail do not exhibit a current allocation-length truncation.', 'evidence':'inner_rx rounds 12*N to16, zeros padded buffers, computes LLR over actual valid RE; unscrambling uses unaligned 8-int16 blocks then scalar remainder. First-DMRS channel average rounds 6*N to16, causing <1.1% zero-padding dilution, not a demonstrated catastrophic 134-vs135 cliff.'},
  {'conclusion':'Actual SISO Type1 estimator is allocation-local, not indexed by a uint8 PRB count.', 'evidence':'Loops3*N and6*N with int counters; sampled FFT indices modulo4096; local output12*N. max_ch is overwritten rather than accumulated but its scale branch is nrOfLayers>1, inactive here.'},
  {'conclusion':'Known unrelated suspect branches are not current evidence.', 'evidence':'Type2 extraction start-index handling and full-FFT-crossing energy logic warrant separate review; all current captures are Type1 and neither allocation crosses FFT wrap. Do not attribute present failure to those branches.'},
  {'conclusion':'Current gNB receiver source and cached own UE source provenance are available; supplier receive implementation was not freshly compared.', 'evidence':'Five UE mapping helpers were compared to cached supplier and match after comment/format normalization. No claim of whole receive pipeline or installed supplier binary equivalence.'}],
 'native_gnb_chest_diagnostic':{
  'option':'--chest-freq 0|1','native_default':0,'chest_time_unchanged':0,
  'chain':'nr-softmodem.c298 get_common_options -> softmodem-common.h129 CHEST_FREQ default0 -> nr-gnb.c407-408 -> nr_ul_channel_estimation.c585',
  'zero':'Type1 two-pilot LS blocks, estimated delay compensation, frequency interpolation and inverse delay',
  'one':'Type1 six-pilot average per RB; actual NO_INTERP=1 writes constant estimate across12RE; skips estimated-delay path',
  'meaning':'Receiver algorithm experiment, preserving real CRC/HARQ; not RF calibration or conformity proof',
  'preview':'audit_validity_20261114/gnb_chest_preview/delivery.json'},
 'gnb_ldpc_iterations':{
  'actual_field':'L1s.[0].max_ldpc_iterations','default':8,
  'source_chain':'gnb_config.c816 reads L1 parameter -> nr_init.c436 new_gNB_ulsch -> nr_ulsch_decoding.c69 stores and210 assigns TB max iterations',
  'limitation':'--max-ldpc-iterations is a UE option. Do not use it as a proven native gNB option. Own exact parameter-header hash not fetched in this maintenance session; cached supplier header documents same default8.'},
 'snr_caution':{
  'source':'gNB_scheduler_primitives.c4336 returns avg_snr+tpc_in_flight; EMA constant0.975 at4356 and accumulator updated4375–4465',
  'observed':'219 bounded failures CQI144–146 encode8–9dB; successful phase CQI160 encodes16dB. 220 non-DTX failures158–162 encode15–17dB.',
  'interpretation':'Periodic ~29dB MAC value includes control-state prediction and is not a calibrated per-TB SNR measurement. Existing PUSCH generator uses fixed AMP; requested dBm/TPC is not implemented as calibrated RF amplitude here. This invalidates the inference that reported29dB proves adequate received UL quality; it does not prove a single root cause.'},
 'limits':['No live UL IQ/DMRS/LLR captured by this audit; no RF EVM or absolute power inference.','220 changes the scheduler resource region and resulting adaptation; it is not a fixed-MCS right-vsleft link-budget measurement.','Low-rate CQI and CRC are receiver-dependent; distinguish actual frequency response from estimator bias using bounded receiver-only comparison.'],
 'files':[
  proof(base+'openair1/PHY/NR_TRANSPORT/nr_ulsch_demodulation.c','76-163,197-205,258-279,382-414,538-575,645-704'),
  proof(base+'openair1/PHY/NR_ESTIMATION/nr_ul_channel_estimation.c','27,133-244,279-336,473-495,585'),
  proof(base+'openair1/PHY/NR_REFSIG/nr_dmrs_rx.c','46-82'),
  proof(base+'openair1/PHY/NR_UE_TRANSPORT/nr_ulsch_ue.c','278-289,428,1231,1435'),
  proof(base+'openair1/PHY/NR_TRANSPORT/nr_ulsch_decoding.c','57-69,210'),
  proof('audit_timing/gnb/ran/executables/nr-gnb.c','407-408'),
  proof('audit_timing/gnb/ran/executables/nr-softmodem.c','298'),
  proof('audit_timing/ue/ran/executables/softmodem-common.h','96-97,129-130'),
  proof('audit_vendor_rf/bearer_source_gnb/openair2/GNB_APP/gnb_config.c','816'),
  proof('audit_vendor_rf/amplitude_source_vendor_gnb/openair2/GNB_APP/L1_nr_paramdef.h','30,62'),
  proof('audit_vendor_rf/link_adaptation_gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_primitives.c','4336-4465')]
}
for start,n in ((0,135),(139,134),(12,123)):
    k=(2458+12*start)%4096
    pilot=6*n;padded=(pilot+15)//16*16
    report['geometry'].append({'rb_start':start,'rb_size':n,'FFT_bin_start':k,'FFT_bin_end':k+12*n-1,'wrap':k+12*n>4096,'gold_complex_start':6*start,'gold_complex_end_exclusive':6*(start+n),'first_DMRS_valid_RE':pilot,'first_DMRS_padded_RE':padded,'zero_padding_fraction':(padded-pilot)/padded})
p=R/'audit_validity_20261114/ul-pusch-receiver-source-audit-20261116.json'
p.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');print(json.dumps({'report':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}))
