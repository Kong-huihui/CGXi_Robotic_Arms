from pathlib import Path
import json

p = Path(__file__).resolve().parent
model = json.loads((p/'model-results.json').read_text())
report = {
 'scope': 'Readonly fresh owned gNB adapter and lower transport; cached supplier source/native disassembly; source-derived local model. No UE access, source deployment, RF, or build.',
 'conclusion': [
  'The gNB-only absolute-modulo patch is a real range/epoch-dependence correction. Historical two-sided ring71 does not invalidate a controlled gNB-only trial.',
  'For normal bounded relative timestamps, every accepted old write has the same sample address after the patch. A whole-frame change in slot0_timestamp cannot create a fractional-slot phase error by itself.',
  'No evidence from this audit establishes that modulo addressing causes the remaining UDP125 DTX or throughput limit. The patch does not restore a packet whose payload the poll thread already copied, and does not clear stale IQ or validate generation.',
  'A rejected boundary write can lose its entire slot in the old path; modulo can salvage an unconsumed suffix, but the first control symbols have already missed their host copy deadline in the earliest boundary case.'
 ],
 'mapping': {
  'constants': {'frame_samples':1228800,'slot_samples':61440,'packet_samples_per_bank':2048,'packet_lead':64,'runtime_gnb_advance':93},
  'writer_old': 'int32(T - RX_frame_epoch - 93); subtract frame once if >=frame; reject negative or >frame; otherwise copy with one wrap.',
  'writer_patch': '(T - 93) mod frame, computed after reducing T to avoid unsigned underflow; nsamps<=frame and 1<=cc<=8 guards.',
  'poll_reader': 'For incoming sequence SN, outgoing sequence SN+64; read bank=(SN+64)&7, sample=((SN+64)>>3)%600*2048. No extra 93-sample shift in this stage.',
  'calibration': 'The patch correctly preserves gNB 93-sample advance. Applying the UE 1473-sample reader convention here would be a different, incorrect transformation.',
  'rx_reader': 'Initial epoch is selected at slot_id divisible by 2000, hence a whole frame. Each wrap sets epoch=new_continuous_timestamp-wrap_remainder. Variable read lengths preserve the invariant.',
  'oai_epoch': 'Own adapter subtracts one initial hardware epoch for OAI and adds it back before driver TX. RU ts_offset similarly cancels between receive and transmit in the normal path; these operations do not add an extra ring phase.'
 },
 'clear_and_generation': {
  'startup': 'Both RX and TX arrays zeroed once in dpdk_device_start.',
  'steady_state': 'Neither gNB trx_dpdkrf_read nor lower packet sender clears TX IQ after use, in current or supplier source/native reader. Unwritten samples therefore repeat previous ring content one frame later.',
  'tdd': 'Stable 10ms-periodic TDD gaps normally remain startup zero because they are never written, except intended burst extensions. A missed/late write in a used DL region repeats stale DL IQ.',
  'patch_limit': 'The modulo patch changes address admission only; it adds no zeroing, sample generation validation, publication fence, or completion deadline.',
  'late_admission': 'Newly admitted wholly late writes cannot repair current air samples. They also overwrite ring storage that will be reused next frame. Ordered future writes usually replace those samples again, but modulo alone does not protect a previously published newer generation from an out-of-order older write.'
 },
 'normal_and_boundary_model': {k:model[k] for k in ['original_accepted_cases_identical_offsets','original_rejected_cases','identical_copy_sample_checks','reader_variable_length_epoch_invariant_cases','sl_ahead6_full_slot_cases_including_extension','boundary_partial_salvage']},
 'large_delta_counterexample': {
  'relative_timestamp_minus_delay':4294967296,
  'old_narrowed_offset':0,
  'correct_modulo_offset':311296,
  'meaning':'A relative epoch error of about 34.95 seconds can alias through signed int32 conversion, so accepted-address equivalence is restricted to realistic bounded relative deltas. Absolute hardware timestamp being large is insufficient: T-epoch cancels it normally.'
 },
 'udp125_observation': {
  'visible_bounds_errors':model['udp125']['rejections_visible'],
  'offset_counts':model['udp125']['offset_counts'],
  'first_slot0_timestamp':model['udp125']['first_slot0'],
  'all_errors_sample_time_after_first_slot0_seconds':[model['udp125']['sample_seconds_min'],model['udp125']['sample_seconds_max']],
  'interpretation':'The printed −413 cases are T=epoch−320 (consistent with RU burst extension), not a new 413-sample calibration. −184413 and −245853 correspond to starts 3/4 slots behind epoch; a full-slot copy for those calls is already wholly consumed.',
  'timing_limit':'Bounds lines first appearing at radio.log line10642 still carry sample times10.4885s, almost identical to lines293–346. printf buffering/asynchronous OAI logging defeats line-order classification. These events are concentrated early in radio sample time; do not label them sustained loaded-window failures without a monotonic time/cursor anchor.',
  'rate_limit':'Zero measured imissed during the UDP window does not show that upper-layer generation met TX deadlines. Conversely, early buffered bounds messages do not show that it missed them during that same window.'
 },
 'synchronization': {
  'slot0':'Plain shared uint64 is a C data race. On the deployed x86_64 natural alignment avoids torn 64-bit loads; observing old vs new whole-frame epoch changes original admission, not modulo sample phase. Patch removes this shared variable from TX address calculation.',
  'rx_ready':'lastFrameIdxRx is published after antenna7 data copies; busy-wait uses full compiler/CPU barrier. It waits until counter*2048>=requested_end, conservatively one extra packet. A missing packet followed by later antenna7 can still leave old RX samples despite contiguous timestamps.',
  'tx_iq':'There is no producer/consumer generation ownership protocol for ring payload. A concurrent memcpy near the deadline can yield mixed old/new packet content; modulo does not serialize those copies. Adding an atomic epoch alone would not fix that race.',
  'risk_boundary':'Avoid per-packet locks/fences or blanket zeroing as an unmeasured fix: they can shift realtime behavior or erase a writer still publishing. First locate late producer vs missing packet vs wrong hardware state.'
 },
 'suggested_controlled_trial': [
  'First require verified current hardware LO/rate/gain state, because the outstanding control-ACK problem can confound earlier comparisons.',
  'Keep UE layout, NRUE pipeline, K1, gNB min_rxtxtime, CPU profiles, lead64, gain, DPDK and traffic constant; apply only the existing root gNB ring patch with exact rollback manifest.',
  'Use the existing low-overhead before/after GTP and DPDK counters plus identical sustained throughput measurement. Compare DTX and HARQ deltas in the same interval, not whole-session cumulative totals.',
  'If adding evidence, count boundary rejection and start-before-poll-copy-cursor in the writer, preferably single-writer counters with a bounded aggregate. Include monotonic timestamps for rare detail events so stdio buffering cannot misclassify startup as load. Avoid the previously expensive per-packet generation probes for a first performance trial.',
  'Interpret improvement as partial late-write recovery/removal of an admission artifact until observed timing proves otherwise; no improvement strengthens the case to investigate UE UL completion/barrier and verified hardware control state.'
 ],
 'source_refs': {
  'current_gnb_read':'current_oai_if.c:201–324',
  'current_gnb_write':'current_oai_if.c:326–412',
  'current_zero_and_delay':'current_oai_if.c:446–447 and580',
  'lower_pack_mapping':'current_dpdkrf_lib.c:217–236',
  'oai_timestamp_and_extension':'audit_timing/gnb/ran/executables/nr-ru.c:159,372,760',
  'supplier_source':'audit_vendor_rf/vendor_gnb_oaiif.c:319–347,420–421',
  'supplier_native':'audit_vendor_rf/vendor_gnb_oai_build_semantics.json / asm.trx_dpdkrf_write and asm.trx_dpdkrf_read',
  'candidate':'patch_gnb_tx_ring.py and vendor_rf_gnb_ring.h',
  'local_preview':'gnb_ring_preview/oai_if.c',
  'reproducible_model':'model_ring_semantics.py and model-results.json'
 }
}
(p/'audit-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print('saved audit-report.json')
