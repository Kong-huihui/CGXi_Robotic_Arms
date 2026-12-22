"""Summarize cached evidence only; no remote access or radio changes."""
from pathlib import Path
import json, math, re

ROOT=Path(__file__).resolve().parents[1]
out={
 'scope':'Local evidence and read-only idle-supplier source. No RF, own UE SSH, gain change or launcher change.',
 'backoff_source':{
  'formula':'int(min(32767 / 10**(backoff_dB/20),32767))',
  'own':'audit_phy_feedback/gnb/openair2/GNB_APP/gnb_config.c:823-825',
  'supplier':'audit_phy_feedback/vendor_gnb/openair2/GNB_APP/gnb_config.c:842-847',
  'supplier_default':'amplitude_source_vendor_ue/openair2/GNB_APP/L1_nr_paramdef.h:65: TYPE_UINT default36',
  'meaning':'Frequency-domain L1 full-scale backoff, not calibrated conducted or radiated dBm.',
  'source_integer_range':'0..40 pass TX_AMP>300. No native lower bound26; this is a software arithmetic range, not a linear RF operating range.',
  'launcher_range':'radio_session.py asserts26..36. No evidence found that26 represents physical hardware/PA limit.',
 },
 'amplitude_table':[],
 'native_current_comparison':{
  'native_tx':'in-place int16 left shift4 modulo wrap; installed gNB and UE adapters disassembled',
  'current_tx':'out-of-place int32 multiply16 then int16 saturation; source unchanged by reliable control and paired lower layout',
  'identical_input_interval':[-2048,2047],
  'saturator_scope':'Each I and Q signed16 component independently; counted samples denominator is2*complex_nsamps.',
  'frequency_vs_time_domain':'gNB TX_AMP is resource-element magnitude scaling; OFDM sum can exceed it. TX_AMP<2048 does not guarantee no adapter saturation.',
  'ssb':'PSS and SSS use +/-23170 Q15 times gNB TX_AMP>>15; PBCH/PDCCH/PDSCH use same gNB TX_AMP, with DMRS CDM boost as configured.',
  'native_rx':'raw int16; no hidden shift, headroom, conjugation, swap or gain',
  'current_rx':'Initialshift2 multiplies by4 with saturation; postsync0 is raw like native. It adds no analog SNR.',
  'rx_thresholds':{'shift0_exact_all_int16':True,'shift1_exact_input':[-16384,16383],'shift2_exact_input':[-8192,8191]},
  'headroom':'DPDKRF_RX_HEADROOM is absent from current paired manifests. Initial clipped counts alone cannot be assigned to PDSCH; postsync0 has no adapter clipping step, but ADC or internal FFT saturation remain distinct possibilities.',
 },
 'fixed_point_chain':{
  'fft':'slot_fep_nr.c calls dft4096 with scale=1; recursion uses scaled1024 transforms and final arithmetic rightshift1. Prior six-library numerical tests matched. No hidden vendor FFT gain established.',
  'channel_normalization':'Supplier nr_dlsch_demodulation.c:1199 log2_maxh=log2(channel_power)/2+1; matched filter and channel magnitudes rightshift by this value. A digital amplitude factor changes LLR scale and quantization even when RF SNR is unchanged.',
  'int16_stage':'Channel magnitude and compensated I/Q use signed32 intermediate then signed16 pack/saturation. LLRs initially signed16.',
  'decoder_stage':'Own and native nrLDPC_coding_segment_decoder.c:192/183 pack rate-unmatched combined LLRs to signed8[-128,127]. Existing near32767 LLR rail diagnostic does not establish absence of this final clipping.',
  'limits':'No current-business raw PDSCH IQ or post-rate-unmatch LLR distribution exists in this audit. Prior sparse low-MCS LLR peaks17..61 did not show obvious8-bit clipping, but cannot characterize current MCS17..19.',
 },
 'historical_200M':{
  'evidence':'evidence/supplier-20261103/baseline-summary.json',
  'receiver_mbps':[194.089340844053,200.975548837071],
  'gnb_backoff_db':36,'gnb_tx_amp':519,'mcs_table':0,'mcs':28,
  'dl_rounds':[33398,2073,4,0],'pucch_dtx':0,
  'ue_rx_gain':30,'ue_tx_gain':0,'ue_fo_compensation':1,'continuous_fo_compensation':0,
  'fo_evidence':'Historical CLI has --ue-fo-compensation and --ue-rxgain30, no cont-fo-comp/txgain; native defaults cont0/txgain0 and actual log retunes3349380000 to3349379513, matching native cont0 branch.',
  'cfo_software_candidate':'cont1 skips post-detection LO retune, rotates each RX symbol and valid UL write, updates residual offset from successful PBCH via PI. It was not historical200M configuration. Current reliable verification/postRX activation require an explicit alternate synchronization hook before testing.',
  'gain_evidence_limit':'Nov3 startup CLI/log requested values. Sept actual RF ACK has RX30x4 and TXatt0x4 but is not a contemporaneous Nov3 transaction; no historical module hash+rawIQ capture.',
 },
 'clip_log_windows':{},
 'interpretation':[
  'First8 positive clip records are censored; reported fraction is over those selected windows, never whole-run or business-only rate.',
  'Nonzero clipping proves current TX is not fully linear at26, but counts without overshoot energy cannot determine EVM or prove this is the dominant bottleneck.',
  'The12..13dB PSS/SSS projection SNR is from earlier IQ captures, not a current PDSCH SINR measurement. It must not be directly compared with historical detector120dB/85 or used as a calibrated power budget.',
  'Paired129 improvement was not repeated by paired131; hold layout/reliable/threads constant and repeat power conditions before causal claims.',
 ],
 'single_factor_experiments':[
  {'id':'tx30','change':'backoff26 to30 only, same initialRX2/post0, reliable/control targets, paired layout, offered traffic and threads',
   'prediction':'Linear desired amplitude decreases4.00dB; TX clip tails should fall sharply. Better first-attempt BLER/MCS despite lower amplitude supports TX nonlinearity/headroom limitation; worse BLER supports insufficient desired SNR. No claim of unique analog PA diagnosis.',
   'measure':'Repeat receiver TCP goodput, first HARQ retry fraction, PUCCH DTX, MCS/PRB/PDSCH occupancy, existing clip logs and hardware-control verification. Avoid extra hotpath diagnostics as a new factor.'},
  {'id':'tx36','change':'from stable30 to36 only, keeping postsyncRX0 and all steady-state settings; matches historical gNB amplitude',
   'prediction':'Another6dB desired amplitude reduction should nearly eliminate observed TX adapter clipping. A performance recovery at519 supports nonlinear amplitude mechanism; deterioration limits that hypothesis.',
   'startup_caveat':'Initialsync2 may no longer acquire. If separate acquisition-only gain adjustment is needed, label this explicitly rather than silently bundling changes; it need not affect postsync0 steady state.'},
  {'id':'rx_numeric','change':'After selecting fixedTX setting, postsyncRX0 to1 only while initialRX remains2 and analoggain30',
   'prediction':'Adds6.02dB numerical amplitude but no analog SNR. Improvement without changed RF controls suggests fixed-point quantization/LLR scaling; degradation suggests FFT/equalizer/LLR headroom. Default raw0 already matches native.',
   'limits':'Do not attribute any improvement to increased radio sensitivity. Early raw clipping near UE UL can be self-leakage and must be separated from DL symbols.'},
 ],
 'stronger24_22':'Mathematically supported, but postponed by parent. Both raise existing TX clipped tails; gains are not predictably linear. No source/config evidence ties historical200M to these stronger values.',
}
base=int(32767/10**(26/20))
for bo in [36,32,30,28,26,24,22]:
 a=int(32767/10**(bo/20))
 out['amplitude_table'].append({'backoff_db':bo,'tx_amp':a,'relative_amp_to26':a/base,
  'relative_db_to26':20*math.log10(a/base),'pss_positive_re':(a*23170)>>15,
  'pss_negative_re':(-a*23170)>>15,'time_input_positive_clip_threshold':2048})
for case in ['ctrl127','ctrl128','paired129','pairoff130','pairon131']:
 result={}
 for role in ['gnb','ue']:
  p=ROOT/'private_snapshots/recent'/case/role/'radio.log'
  if not p.exists():continue
  s=p.read_text(encoding='utf-8',errors='replace')
  found=[]
  for lineno,line in enumerate(s.splitlines(),1):
   m=re.search(r'DPDKRF_TX_SCALE clipped=(\d+) samples=(\d+)',line)
   if m:
    n,d=map(int,m.groups());found.append({'line':lineno,'clipped_words':n,'total_words':d,'fraction':n/d})
  result[role]={'positive_windows':found,'weighted_selected_fraction':sum(v['clipped_words']for v in found)/sum(v['total_words']for v in found) if found else None,
   'initial_rx_shift':re.findall(r'DPDKRF_RX_SCALE shift=(\d+)',s),
   'post_rx_shift':re.findall(r'DPDKRF_RX_AFTER_TUNE_SHIFT active=(\d+)',s)}
 out['clip_log_windows'][case]=result
dest=Path(__file__).with_name('amplitude_headroom_current.json')
dest.write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps({'output':str(dest),'amplitude_table':out['amplitude_table'],'clip_windows':{c:{r:x['weighted_selected_fraction']for r,x in v.items()}for c,v in out['clip_log_windows'].items()}},indent=2))
