"""Read whitelisted local evidence and write amplitude/synchronization audit."""
from pathlib import Path
import hashlib,json,re
ROOT=Path(__file__).resolve().parents[1];OUT=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256((ROOT/p).read_bytes()).hexdigest()
cases={}
names={'nr-softmodem','nr-uesoftmodem','libdpdkrf.so','liboai_dpdkrfdevif.so','libdfts.so','libldpc.so'}
for case in ('long170','recover185','narrow187','syncdiag188'):
 cases[case]={}
 for role in ('gnb','ue'):
  rel=f'private_snapshots/recent/{case}/{role}/manifest.json';d=json.loads((ROOT/rel).read_text())
  t=(ROOT/f'private_snapshots/recent/{case}/{role}/radio.log').read_text(errors='replace')
  files={Path(k).name:v for k,v in {**d['files'],**d.get('mapped_libraries',{})}.items() if Path(k).name in names}
  cases[case][role]={'manifest_sha256':sha(rel),'binaries':files,'env':{k:v for k,v in d['env'].items() if k in ('DPDKRF_RX_SHIFT','DPDKRF_RX_AFTER_TUNE_SHIFT','DPDKRF_RX_HEADROOM','DPDKRF_LDPC_INPUT_SHIFT','DPDKRF_GNB_SISO_COPY_MODE')},'tx_amp':re.findall(r'TX_AMP = (\d+) \(-?(\d+) dBFS\)',t),'control_readbacks':list(dict.fromkeys(re.findall(r'ctrl_recv:.*',t)))[:12]}
t=(ROOT/'private_snapshots/recent/syncdiag188/ue/radio.log').read_text(errors='replace')
sss=[{'success':int(a),'pci':int(b),'metric':int(c)} for a,b,c in re.findall(r'MIGRATION_SSS success=(\d+) pci=(\d+) metric=(\d+)',t)]
supplier=json.loads((OUT/'receive_amplitude_audit/supplier-source-manifest.json').read_text())
source_paths=[
 'audit_vendor_rf/gnb_amp_shift_binary_audit.json','audit_vendor_rf/amplitude_headroom_current.json','audit_vendor_rf/rf_initialization_and_history_findings.json',
 'audit_resync_20261114/phy/sync_replay/ue-source/openair1/PHY/NR_UE_TRANSPORT/sss_nr.c',
 'audit_resync_20261114/phy/sync_replay/ue-source/openair1/PHY/NR_REFSIG/sss_nr.h',
 'audit_resync_20261114/phy/sync_replay/syncdiag188-replay-results.json',
 'audit_resync_20261114/phy/sync_replay/exact-function-provenance.json',
 'audit_validity_20261114/receive_amplitude_audit/supplier-rx-sss.asm',
 'audit_vendor_rf/gnb_amplitude_gnb/openair1/PHY/NR_TRANSPORT/nr_pss.c',
 'audit_vendor_rf/gnb_amplitude_gnb/openair1/PHY/NR_TRANSPORT/nr_pbch.c',
 'audit_phy_feedback/amp_ssb.txt',
]
d={
 'schema':1,'scope':'Current/local evidence plus one read-only idle supplierUE source/objdump session; no ownUE SSH, production changes or RF/control actions.',
 'main_findings':[
  'The decisive current acquisition failure is an absolute SSS fixed-point metric below30000 after strong PSS detection. Exact same-IQ source replay confirms a numerical receive-amplitude limitation for these samples; this is not proof of low over-the-air SINR.',
  'gNB main, adapter, lower, DFT and LDPC hashes are identical from long170 to185/187/188, with TX_AMP1642/backoff26 and main hardware TXattenuation0. No changed gNB SSB/PBCH/PDSCH scaling has been identified.',
  'UE adapter/lower/DFT/LDPC hashes and initial RXshift1 are unchanged. UE main changed from5e62 to a286 for recovery work; this audit does not call those whole executables identical. Actual current SSS formula and supplier threshold are independently checked.',
  'Supplier installed UE also uses SSS threshold30000 and correlation >>15. Both supplier/current reference sequence values are +/-1; the AMP argument is explicitly ignored in SSS reference construction. AMP11 is not an SSS metric gain knob.',
 ],
 'cases':cases,
 'sss_current':{
  'observations':sss,
  'formula':'For each of127 subcarriers: tmp=conj(PSS_received)*PSS_sign; shift=floor(log2_approx(|tmp|^2)/2); compensated=tmp*SSS_received >>shift; metric=max_phase(sum(SSS_sign*Re(rotation_Q15*compensated))) >>15.',
  'amplitude_semantics':'Uniform RX scaling by2 multiplies numerator by4 and typically increases channel-normalization shift by1, so compensated SSS/metric scale approximately2. Rounding, FFT/complex-product overflow and int16 saturation can break the relation. Digital scaling does not improve analog signal/noise ratio.',
  'exact_replay':{'source':'audit_resync_20261114/phy/sync_replay/syncdiag188-replay-results.json','baseline_sss_metric':23491,'times2_metric':45768,'times4_metric':92200,'baseline_noise_metric':2742,'times2_noise_metric':5446,'times4_noise_metric':10541,'clip_words':0,'scope':'PSS/SSS only; no PBCH CRC or PDU success asserted.'},
  'supplier_actual_binary':supplier,
  'supplier_instructions':{'rx_sss_nr_0x356168':'sar $0xf,%rdx','rx_sss_nr_0x3561a3':'cmp $0x752f,%r12d followed by jg: metric>=30000'},
 },
 'transmit_relative_scaling':{
  'runtime_amplitude':'32767*10^(-backoff/20), truncated to integer; current26=1642, historical36=519. This is digital amplitude, not calibrated antenna dBm.',
  'PSS_SSS':'Signed real RE = (TX_AMP * +/-23170)>>15. Ideal magnitude TX_AMP/sqrt2.',
  'PBCH_and_PBCH_DMRS':'QPSK components +/-16384 times TX_AMP>>15; each complex RE has ideal magnitude TX_AMP/sqrt2, same energy as PSS/SSS. No dedicated hidden SSB/PBCH boost found.',
  'PDSCH':'Same runtime TX_AMP with corresponding normalized QAM table. DMRS has the explicit sqrt(numDmrsCdmGrpsNoData) amplitude compensation; compare per occupied RE, not total symbol RMS or RE counts.',
  'bandwidth':'100MHz273PRB and80MHz217PRB both use FFT4096/122.88Msps with threequarter=false. SSB still spans240subcarriers; reducing configured bandwidth does not imply higher SSB amplitude under this implementation.',
  'adapter':'Current TX uses16x saturation; native installed adapter used16x int16 wrap. Current RXshift1=2x saturation, native RX raw. Native/current arithmetic differs only outside exact16x TX range[-2048,2047]; actual waveform clipping is resource/time dependent.',
  'clip_evidence_limit':'long170 logged initial positive TX clipped windows;185/187 before-access logs show no positive TX clips. Long170 full-band business clipping must not be assigned to sparse SS-only symbols. No conducted EVM measurement is available.',
 },
 'supplier200_limitations':{
  'verified_user_plane':'Historical194.09 and200.98Mbps receiver TCP30s; SISO273PRB/table0 selectedMCS28.',
  'runtime':'TX_AMP519/backoff36; requestedUErxgain30 and nativeRXshift0. This is10dB less gNB digital amplitude than current26.',
  'missing':'No contemporaneous rawIQ, conducted gain calibration, full RF register readback or historical SSS metric distribution. Detector120dB/85 averages are not calibrated RSRP/SINR and cannot be compared numerically with present6dB guard estimate.',
 },
 'measurement_and_experiment_design':[
  'Prefer the now-proven same-IQ exact OAI replay over changing TX power or analog gain. Preserve source/library SHA, timestamp, packet-validity mask, nominal carrier and digital-shift stage.',
  'For a live validation, scale only the private initial-synchronization sample copy, retaining steady-state RXshift1. Do not scale the shared RX ring twice, alter thresholds, manufacture successful CRCs or assume SSS success implies PBCH. Verify PSS+SSS then real PBCH CRC, PDU and receiver goodput.',
  'Record saturation counts before and after scaling and the actual PSS/SSS FFT/compensated-value ranges. Global40ms RMS or sparse clipping counts do not characterize SS symbols; separate SS, DL traffic and UE self-TX periods.',
  'For RF comparisons, estimate per-SSS-RE linear power using CP-excluded useful samples, same FFT normalization and selectedSSB. Report dB relative to digital full scale or arbitrary digital units unless ADC/gain-to-antenna calibration is available.',
  'Use matching SSS/PBCH-DMRS resources and explicit channel/noise estimation for an SS-SINR estimate. Guard-tone power/projection residual and PSS peak-to-average ratio remain diagnostic proxies; neither is automatically standardized SS-SINR.',
  'Input scaling is an internal implementation choice preserving over-air modulation/resources. Its success is not RF conformance certification or proof of EVM/ACLR/sensitivity limits.',
 ],
 'primary_sources':[
  {'url':'https://www.etsi.org/deliver/etsi_ts/138200_138299/138215/17.05.00_60/ts_138215v170500p.pdf','clauses':['5.1.1','5.1.5'],'support':'SS-RSRP concerns linear SSS-RE power; SS-SINR uses matching signal and noise/interference contributions. FR1 reference is UE antenna connector. These definitions do not specify OAI integer detection threshold30000.'},
  {'url':'https://www.etsi.org/deliver/etsi_ts/138200_138299/138211/17.04.00_60/ts_138211v170400p.pdf','clauses':['7.4.2.2','7.4.2.3','7.4.3'],'support':'PSS/SSS sequence and SS/PBCH mapping specifications. Internal host numeric range is not an emitted waveform power certification.'},
 ],
 'evidence':[{'path':p,'sha256':sha(p)} for p in source_paths],
}
target=OUT/'receive-amplitude-findings.json';target.write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8');print(json.dumps({'output':str(target),'sha256':sha(str(target.relative_to(ROOT)))}))
