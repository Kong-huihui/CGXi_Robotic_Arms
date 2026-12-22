from pathlib import Path
import json,hashlib,statistics
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
read=lambda p:json.loads(Path(p).read_text(encoding='utf-8'))
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
manifest=read(HERE/'candidate-manifest.json');tests=read(HERE/'scratch-test-results.json');modes=read(HERE/'mode-tests.json');iq=read(HERE/'real-iq-comparison.json')
assert all(x['exit']==0 for x in tests['builds'].values()) and modes['all_passed']
counts=[json.loads(t['stdout']) for t in tests['tests']];assert all(t['passed'] for t in counts)
bench={}
for n in [4096,61440]:
 v=[next(t for t in b['timings'] if t['samples']==n) for b in modes['benchmark_repeats']]
 bench[str(n)]={'old_ns_median':statistics.median(x['old_ns'] for x in v),'new_ns_median':statistics.median(x['new_ns'] for x in v),
 'ratio_median':statistics.median(x['new_ns']/x['old_ns'] for x in v),'ratio_min':min(x['new_ns']/x['old_ns'] for x in v),'ratio_max':max(x['new_ns']/x['old_ns'] for x in v)}
manifest['validation']={'full_actual_OAI_TU_compile':True,'fixture':'verbatim legacy and candidate functions, actual OAI headers/SIMD/get_sin_cos','cases_per_mode_build':1140,
 'total_main_fixture_cases':sum(x['cases'] for x in counts),'build_modes':['normal','ASan+UBSan'],'OFF_byte_identical_to_legacy':True,'in_place_equals_out_of_place':True,
 'tail_and_canary_and_input_preservation':True,'test_lengths':[0,1,4,7,8,127,128,129,4096,61440],'sample_offsets':['INT_MIN',-1024,0,27,1228799,'INT_MAX'],
 'boundary_frequencies':'includes positive/negative 937.5Hz adjacent values and 1875Hz adjacent values','ON_max_phase_error_rad':max(x['max_phase_rad'] for x in counts if x['mode']==1),
 'ON_max_magnitude_error':max(x['max_magnitude_error'] for x in counts if x['mode']==1),'environment_mode_tests':10,'actual_IQ_and_tone_cases':30,
 'benchmark':bench,'benchmark_limit':'Idle vendor CPU2, Haswell build, five repeats; not ownUE real-time deadline or performance proof.',
 'not_validated':['production full link/run','RF throughput or spectral conformance','actual runtime PI frequency','very large FO outside tested +/-4000Hz range','global cross-call phase continuity'],
 'sanitizer_limit':'standalone code and inline SIMD compiled with ASan/UBSan; no RF, no production process, no leak check'}
manifest['evidence_hashes']={p:sha(HERE/p) for p in ['fixture.c','scratch-test-results.json','mode-tests.json','real-iq-comparison.json','real-iq-execution.json','real-iq-inputs.json']}
if (HERE/'edge-tests.json').exists():
 edge=read(HERE/'edge-tests.json');assert all(t['exit']==0 for t in edge['tests'])
 parsed=[json.loads(t['stdout']) for t in edge['tests']]
 manifest['validation']['additional_edge_cases']=sum(t['high_amplitude_cases']+t['adjacent_call_cases'] for t in parsed)
 manifest['validation']['high_amplitude_behavior']='Original int16 wrap semantics preserved, explicitly checked against int64 arithmetic oracle; not a saturation or no-distortion guarantee.'
 manifest['validation']['adjacent_calls_max_difference_rad_ON']=max(t['max_whole_vs_split_phase_difference_rad'] for t in parsed if t['mode']==1)
 manifest['validation']['adjacent_calls_limit']='Compared whole vs split calls at same FO, including non128 offsets and crossing10ms; excludes signedINT timestamp wrapping, which remains unchanged.'
 manifest['evidence_hashes']['edge-tests.json']=sha(HERE/'edge-tests.json')
(HERE/'candidate-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
report={
 'conclusion':'A verified intra-call oscillator quantization defect has a bounded default-OFF candidate. No evidence yet that it restores current throughput, and it is shared by earlier successful long170.',
 'verified_binary':'actual sealed3e disassembly+PT_LOAD constants; active465b inherits unchanged common-PHY object. Actual ownUE source SHA ee968ff9a711345d3984cfbaeab82c8e0e58e5b7353813e5d7077f0753ef1a5b was independently confirmed by timing agent.',
 'binary_evidence':['audit_resync_20261114/timing/prach_linear_amp/active3e-fo-disassembly.json','audit_resync_20261114/timing/prach_linear_amp/active3e-fo-constants.json'],
 'mathematics':{'legacy_increment_quantum_hz':1875,'legacy_zero_increment_hz':'strict abs(FO)<937.5','new':'immutable first128 Q14 phasors multiplied by cumulative double block phase through unchanged512-phase LUT, rather than multiplying repeatedly by one quantized increment','extra_stack_bytes':512,'cross_call_state_added':False,'timestamp_API_changed':False},
 'scope':{'initial_PSS_SSS_PBCH':'nr_initial_sync.c uses its separate per-sample double sin/cos compensation. This patch does not modify initial search, SSS threshold, PBCH CRC or private-sync gain.',
 'DL':'nr_slot_fep calls helper before each FFT, using rx_offset as first-sample phase anchor. Existing code still compensates inter-symbol common phase where block increment is zero; defect is intra-symbol phase slope/ICI.',
 'UL':'RU_write valid-TX path applies opposite residual frequency sign at same TDD carrier to generated IQ before write reorder. Larger writes experience larger intra-call phase omission.',
 'PI':'Successful regular PBCH updates residual estimate/PI; candidate does not change estimator or gains. Its behavior may change because input correction is more accurate. No actual runtimePI telemetry available.',
 'preserved':'int sample_offset narrowing and per-call anchors remain; no global cross-call continuity guarantee, no carrier-retune or scheduling/CRC/ACK changes.'},
 'observed_CFO':iq['CFO_logs'],
 'true_IQ_reference_example':next(r for r in iq['rows'] if r['input']=='real-sync188-4096' and r['fo_hz']==-513),
 'not_a_causal_explanation':'197 and170 initial CFO values overlap and share old defect. Initialsync power metric58 versus52 includes197 privateIQ times2 (6.02dB), not demonstrated RF increase. High-MCS cliff can arise from real low SINR, phase/noise/nonlinearity/timing or fixed-point effects; no actual PDSCH LLR captured yet.',
 'normative_interpretation':{'source':'https://www.etsi.org/deliver/etsi_ts/138200_138299/138211/18.03.00_60/ts_138211v180300p.pdf','sections':['5.3 OFDM baseband generation','5.4 modulation and upconversion'],
 'engineering_inference':'Improving numerical approximation of the intended complex exponential is an implementation correction, not permission to change the standard waveform or receiver decision semantics. The candidate changes no modulation mapping, CRC or HARQ decision. These offline tests do not certify 3GPP conformance.',
 'EVM_distinction':'Waveform error versus an offline double reference is not the equalized transmitter EVM test in TS38.104. No claim of satisfying RF EVM, frequency accuracy or emissions limits.'},
 'suggested_controlled_validation':['Preserve active465b and all source/object/library hashes; independently reproduce baseline link before changing only nr_phy_common object.','Same candidate binary OFF then ON; same PRACH reference, sync gain, legal carrier, MCS ceiling, RX scale, thread layout and measurement duration.','Require actual mapped exe/hash and exactly one ON initialization log; distinguish cold sync vs business path.','Check real PBCH/PDCP/HARQ CRC, feedback, hardware packet drops and CPU deadlines; rollback on recovery or scheduling regression.'],
 'candidate_hashes':{k:manifest[k] for k in ['candidate_source_sha256','header_sha256','patch_sha256']},'validation':manifest['validation'],'production_modified':False,'RF_started':False}
(HERE/'review-report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
quality={
 'cases':['amp197','long170'],'scope':'Measurements are not a single-factor comparison; legal carrier, board normal-state intervention, main resync/private-sync gain and PRACH fixed coefficient changed.',
 'initial_CFO':iq['CFO_logs'],
 'digital_SSB_RSRP':{'amp197_logged_dB_per_RE':58,'long170_logged_dB_per_RE':52,'formula':'integer 10*log10(nr_ue_calculate_ssb_rsrp(...)) from frequency-domain synchronization IQ; not calibrated dBm.','source':'audit_resync_20261114/phy/sync_replay/ue-source/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c:368','private_sync_gain_ratio':2,'expected_power_metric_delta_dB':6.020599913279624,'amp197_gain_normalized_approx':51.979400086720375,'inference':'These integers are consistent after digital scale correction, but cannot establish equal SINR or channel/noise quality.'},
 'successful_PUCCH_SNR_dB':{'amp197':21.4,'long170':21.5,'meaning':'UL PUCCH successful-detection subset, not downlink PDSCH SNR; failure samples selection-biased.'},
 'actual_DL_SNR_noise_channelpower_LLR':{'recorded':False,'reason':'Relevant diagnostics were OFF; HARQ placeholders snr10=-1 are not measured SNR. RRC capability/threshold values are configuration, not observations.','actual_PDSCH_LLR_capture':False},
 'RV0_sampled_CRC':{'amp197':{'mcs16':[0,585],'mcs17':[1,449],'mcs18':[8,224],'mcs19':[98,163],'mcs19_TBS118896':[74,121]},'long170_mcs19':[184,42903],'format':'[failed,total], deterministic stride31 sample rather than all-TB BLER','interpretation':'197 has genuine high-rate decode failures confirmed before ACK, not only false gNB feedback. A steep code-rate threshold does not by itself distinguish RF SINR/ICI from quantization/LLR or timing defects.'},
 'PBCH_errors_per_measurement_second':{'amp197':63/60,'long170':535/1200},
 'throughput_and_late_PDCP':{'amp197_Mbps':74.81506715275461,'amp197_TCP_retransmits':781,'amp197_unique_late_PDCP':780,'long170_Mbps':112.057753511,'long170_TCP_retransmits':13941,'long170_unique_late_PDCP':13930},
 'physical_packet_drop_confound':{'amp197_gnb_imissed':161165,'amp197_gnb_ipackets':29462278,'long170_gnb_imissed':1447849,'long170_gnb_ipackets':575433225,'both_UE_active_port_and_GTP_drops':0},
 'source_reports':['audit_harq_link/amp197-compact-metrics.json','audit_phy_feedback/amp197-steady-mac.json','audit_phy_feedback/amp197-continuity.json','audit_harq_link/amp197-summary.json'],
 'recommended_next':'Evaluate bounded FO oscillator correction as a true OFF/ON control. If high-MCS CRC cliff persists, real fresh RV0 LLR capture and paired own/vendor decoder replay are still needed to isolate quantization/decoder effects.'}
(HERE/'amp197-vs-long170-quality.json').write_text(json.dumps(quality,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'hashes':report['candidate_hashes'],'validation_cases':manifest['validation']['total_main_fixture_cases'],'benchmark':bench},indent=2))
