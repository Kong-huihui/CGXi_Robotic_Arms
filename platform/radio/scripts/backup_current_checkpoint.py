from remote_ops import connect
from pathlib import Path
import io
def put_lf(sftp, source, destination):
 data=Path(source).read_bytes().replace(b'\r\n',b'\n')
 try:
  with sftp.open(destination,'rb') as current:
   if current.read()==data:return
 except FileNotFoundError:pass
 sftp.putfo(io.BytesIO(data),destination)
root='/home/yuzhuo/fix_oran/hardware_migration_20261113'
ueroot='/home/kong/fix_oran/hardware_migration_20261113'
clients={r:connect(r) for r in ['gnb','ue']}
try:
 sftps={r:c.open_sftp() for r,c in clients.items()}
 for role,r in [('gnb',root),('ue',ueroot)]:
  put_lf(sftps[role],'checkpoint_progress.py',r+'/scripts/checkpoint_progress.py')
  cmd=f'sudo -n python3 {r}/scripts/checkpoint_progress.py && sudo -n chown '+('yuzhuo:yuzhuo' if role=='gnb' else 'kong:kong')+f' {r}/evidence/{role}-diagnostic-checkpoint.json {r}/patches/{role}-adapter.patch {r}/patches/{role}-diagnostics.patch'
  _,out,err=clients[role].exec_command(cmd,timeout=30)
  result=out.read().decode();error=err.read().decode();assert out.channel.recv_exit_status()==0,error
  print(result.strip())
 for f in ['patches/ue-adapter.patch','patches/ue-diagnostics.patch','patches/ue-driver-deadline.patch','patches/ue-driver-transport.patch','patches/ue-driver-control.patch','evidence/ue-diagnostic-checkpoint.json','scripts/patch_sync_diagnostics.py','scripts/patch_rx_scale.py','scripts/patch_rx_headroom.py','scripts/patch_tx_saturation.py']:
  with sftps['ue'].open(ueroot+'/'+f,'rb') as src:
   sftps['gnb'].putfo(io.BytesIO(src.read()),root+'/'+f)
 for f in ['radio_session.py','platform_control.py','measure_throughput.py','backup_current_checkpoint.py','prepare_reference_ue.py','deploy_reference_ue.py','reference_pdcp_compat.py','prepare_reference_gnb.py','reference_gnb_manifest.py','spread_owned_build.py','reference_single_qos_guard.py','reference_ngap_encoder_fix.py','pin_ue_rx_thread.py','deploy_dlsim_probe.py','reference_vendor_io.py','vendor_launch_flags.py','patch_runtime_iq.py','patch_decoder_diagnostics.py','patch_tx_deadline.py','upf_socket_rcvbuf.py','build_reference_current_io.py']:
  put_lf(sftps['gnb'],f,root+'/scripts/'+f)
 for f in ['MIGRATION_STATUS.md','RADIO_RUNBOOK.md','EIGHT_HOUR_REPORT.md','ARCHITECTURE.md','audit_phy_findings.md','audit_phy_management_findings.md']:
  put_lf(sftps['gnb'],f,root+'/docs/'+f)
 for f in ['patch_tx_generation.py','patch_tx_generation_v2.py','vendor_rf_tx_generation.h','patch_poll_burst.py','vendor_rf_poll_burst.h','ue_iq_capture4.c','audit_phy_analyze_iq4.py','audit_phy_spectral_iq4.py','run_iq_probe4.py','ue_iq_capture_banks.c','gnb_zero_iq_probe.c','patch_gnb_tx_ring.py','vendor_rf_gnb_ring.h','patch_siso_copy.py','vendor_rf_siso_copy.h','run_controlled_case.py','patch_ue_delay_override.py','vendor_rf_ue_delay.h','patch_ue_rx_generation.py','vendor_rf_ue_rx_generation.h','patch_quiet_hotpath.py','vendor_rf_quiet_hotpath.h','patch_siso_copy_both_upgrade.py','patch_ue_tx_layout.py','vendor_rf_ue_tx_layout.h']:
  put_lf(sftps['gnb'],f,root+'/scripts/'+f)
 for d in ['audit_timing','audit_vendor_rf','audit_phy_feedback','audit_harq_link']:
  for f in Path(d).iterdir():
   if f.is_file() and (f.suffix in ['.json','.py','.sh','.patch','.h','.inc'] or f.name.endswith(('_test.c','_selftest.c')) or f.name=='selftest.c') and not f.name.startswith(('driver_doc_raw','vendor_driver_instructions_extracted')):
    dest='/evidence/' if f.suffix=='.json' else '/scripts/'
    put_lf(sftps['gnb'],str(f),root+dest+d+'-'+f.name)
 for f in ['dpdk_telemetry.py','summarize_controlled_cases.py','verify_ue_control.py','verify_harq_stride.py','pdcp_reordering_config.py','patch_ue_control_reliable.py','vendor_rf_ue_control.h','owned_thread_snapshot.py','analyze_tcp_windows.py','run_link_trial.py','remote_ops.py','collect_recent_cases.py','push_file.py','run_communication_profile.py','run_robot_uplink.py','make_final_report.py','finalize_long170.py','reference_reliable_v2.py','ue_software_fo.py','verify_gnb_mbuf_reuse.py','verify_gnb_tx_zero_cache.py','verify_gnb_rlc_poll.py','reference_gnb_live.py','reference_gnb_registry.json']:
  put_lf(sftps['gnb'],f,root+'/scripts/'+f)
 put_lf(sftps['gnb'],'prach_capture.py',root+'/scripts/prach_capture.py')
 for f in ['install_prach_capture.py','install_prach_nic_capture.py','collect_prach_capture.py']: put_lf(sftps['gnb'],f,root+'/scripts/'+f)
 put_lf(sftps['gnb'],'run_gnb_state_observation.py',root+'/scripts/run_gnb_state_observation.py')
 put_lf(sftps['gnb'],'release_probe_memory.py',root+'/scripts/release_probe_memory.py')
 put_lf(sftps['gnb'],'run_ue_state_observation.py',root+'/scripts/run_ue_state_observation.py')
 put_lf(sftps['gnb'],'run_iq_inspection.py',root+'/scripts/run_iq_inspection.py')
 put_lf(sftps['gnb'],'recovery_probe.py',root+'/scripts/recovery_probe.py')
 put_lf(sftps['gnb'],'ue_sync_iq_gain.py',root+'/scripts/ue_sync_iq_gain.py')
 put_lf(sftps['gnb'],'continuity_launch.py',root+'/scripts/continuity_launch.py')
 put_lf(sftps['gnb'],'verify_gnb_rx_burst.py',root+'/scripts/verify_gnb_rx_burst.py')
 put_lf(sftps['gnb'],'ue_prach_linear_amp.py',root+'/scripts/ue_prach_linear_amp.py')
 put_lf(sftps['gnb'],'ue_fo_phase_continuous.py',root+'/scripts/ue_fo_phase_continuous.py')
 put_lf(sftps['gnb'],'private_llr_runtime.py',root+'/scripts/private_llr_runtime.py')
 put_lf(sftps['gnb'],'gnb_ul_outcome_diag.py',root+'/scripts/gnb_ul_outcome_diag.py')
 put_lf(sftps['gnb'],'ul_mcs_table_guard.py',root+'/scripts/ul_mcs_table_guard.py')
 put_lf(sftps['gnb'],'nr_tdd_profile.py',root+'/scripts/nr_tdd_profile.py')
 put_lf(sftps['gnb'],'iperf_udp_receiver.py',root+'/scripts/iperf_udp_receiver.py')
 put_lf(sftps['gnb'],'ul_prb_profile.py',root+'/scripts/ul_prb_profile.py')
 put_lf(sftps['gnb'],'pdcch_candidate_profile.py',root+'/scripts/pdcch_candidate_profile.py')
 put_lf(sftps['gnb'],'ul_waveform_profile.py',root+'/scripts/ul_waveform_profile.py')
 put_lf(sftps['gnb'],'ue_tx_observer.py',root+'/scripts/ue_tx_observer.py')
 put_lf(sftps['gnb'],'continuity_monitor.py',root+'/scripts/continuity_monitor.py')
 put_lf(sftps['gnb'],'observe_gnb_progress.py',root+'/scripts/observe_gnb_progress.py')
 put_lf(sftps['gnb'],'rf_channel_plan.py',root+'/scripts/rf_channel_plan.py')
 put_lf(sftps['gnb'],'audit_validity_20261114/ue_security_observation.py',root+'/scripts/ue_security_observation.py')
 # New recovery/validity audit: no fetched raw source trees or private logs.
 for directory in ['audit_resync_20261114','audit_validity_20261114','audit_x310_20261114']:
  for f in Path(directory).rglob('*'):
   if not f.is_file() or any(x in f.parts for x in ['source','private','__pycache__','own_snapshot','vendor_snapshot','ue-source','gnb-source','vendor-source','supplier-source','baseline']): continue
   if f.suffix not in ['.json','.patch','.h','.inc','.py','.md'] and not f.name.endswith(('_test.c','_selftest.c','_harness.c')) and f.name not in ('ue_iq_capture_current.c','gnb_rf_restart_bounded.c','ue_rf_state_observe.c','ue_normal_once_probe.c','ue_iq_capture_mbuf.c','scale_fixture.c','capture_fixture.c','fixture_prefix.c','fixture_suffix.c','fixture_generated.c','native_dft_replay.c'): continue
   label=directory+'-'+f.relative_to(directory).as_posix().replace('/','-')
   dest='/evidence/' if f.suffix=='.json' else ('/docs/' if f.suffix=='.md' else '/scripts/')
   put_lf(sftps['gnb'],str(f),root+dest+label)
 for f in Path('audit_timing/mbuf_reuse').glob('*'):
  if f.is_file() and (f.suffix in ['.json','.patch','.h','.py'] or f.name.endswith('_test.c')):
   dest='/evidence/' if f.suffix=='.json' else '/scripts/'
   put_lf(sftps['gnb'],str(f),root+dest+'audit_timing-mbuf_reuse-'+f.name)
 for f in Path('audit_timing/gnb_ring_audit').glob('*'):
  if f.is_file() and f.suffix in ['.json','.py']:
   put_lf(sftps['gnb'],str(f),root+('/evidence/' if f.suffix=='.json' else '/scripts/')+'audit_timing-gnb_ring_audit-'+f.name)
 for f in Path('audit_timing/pipeline_launcher_review').glob('*'):
  if f.is_file() and f.suffix in ['.json','.patch']:
   put_lf(sftps['gnb'],str(f),root+('/evidence/' if f.suffix=='.json' else '/scripts/')+'audit_timing-pipeline_launcher_review-'+f.name)
 for f in Path('audit_timing/paired_lead_review').glob('*'):
  if f.is_file() and f.suffix in ['.json','.py']:
   put_lf(sftps['gnb'],str(f),root+('/evidence/' if f.suffix=='.json' else '/scripts/')+'audit_timing-paired_lead_review-'+f.name)
 for directory in ['audit_timing/pipeline_build_execution','audit_timing/slot10_phase_review','audit_timing/coding_boundary_audit','audit_harq_link/stride31','audit_harq_link/crc_metadata','audit_harq_link/ldpc_input_shift','audit_timing/slot0_boundary_review','audit_vendor_rf/reference_v2_delivery','audit_vendor_rf/reference_v2_applied_preview','audit_phy_feedback/software_fo','audit_timing/cfo_runtime_review','audit_vendor_rf/mlx5_counter_scope','audit_timing/tx_zero_cache','audit_phy_feedback/reference_gnb_current','audit_vendor_rf/rlc_poll_candidate','audit_timing/rlc_launcher_review','audit_timing/final_postflight']:
  for f in Path(directory).rglob('*'):
   if directory=='audit_timing/coding_boundary_audit' and f.suffix=='.h': continue
   if f.is_file() and (f.suffix in ['.json','.patch','.h','.py'] or f.name=='rlc_poll_test.c') and '__pycache__' not in f.parts:
    label=directory.replace('/','-')+'-'+f.relative_to(directory).as_posix().replace('/','-')
    put_lf(sftps['gnb'],str(f),root+('/evidence/' if f.suffix=='.json' else '/scripts/')+label)
 for f in ['EIGHT_HOUR_RUN.json','ACTIVE_EXPERIMENT_STATE.json','audit_phy_iq_results.json','audit_phy_neighbor_results.json','audit_phy_timefreq_results.json']:
  put_lf(sftps['gnb'],f,root+'/evidence/'+f)
 put_lf(sftps['gnb'],'HARDWARE_AB_PLAN.md',root+'/docs/HARDWARE_AB_PLAN.md')
 for f in ['enable_avx2_transport.py','patch_tx_ring.py','dpdkrf_ring.h','ring_test.c','deploy_ring.py','patch_rx_after_sync.py','port_vendor_ue_amp.py','record_vendor_runtime.py','prepare_exact_vendor_ue.py','restore_trial_defaults.py','rollback_ring_trial.py','vendor_history_audit.py','collect_vendor_history.py','collect_historical_baseline.py','dft_binary_probe.c','compare_dft_binaries.py','ue_iq_capture.c','run_iq_probe.py','analyze_iq_capture.py','gnb_calibration_read.c','collect_signal_evidence.py']:
  put_lf(sftps['gnb'],f,root+'/scripts/'+f)
 for f in Path('evidence').glob('*.json'):
  sftps['gnb'].putfo(io.BytesIO(f.read_text(encoding='utf-8').encode('utf-8')),root+'/evidence/'+f.name)
 for directory in Path('evidence').glob('*'):
  if directory.is_dir():
   for f in directory.glob('*.json'):
    sftps['gnb'].putfo(io.BytesIO(f.read_text(encoding='utf-8').encode('utf-8')),root+'/evidence/'+directory.name+'-'+f.name)
 print('Copied source patches and measurement evidence; raw IQ/authentication logs excluded')
finally:
 for c in clients.values(): c.close()
