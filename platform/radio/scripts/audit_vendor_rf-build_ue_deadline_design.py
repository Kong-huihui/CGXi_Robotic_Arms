"""Save the source-backed UE chronology/design without remote activity."""
import json
from pathlib import Path

folder = Path(__file__).resolve().parent
logs = json.loads((folder / 'ue_deadline_sessions.json').read_text())
metrics = {}
for name, data in logs.items():
    windows = data['margins']
    minimum = min(x['min_samples'] for x in windows)
    metrics[name] = {
        'complete_margin_windows': len(windows),
        'writes_in_complete_windows': sum(x['calls'] for x in windows),
        'late_writes_in_complete_windows': sum(x['late'] for x in windows),
        'min_reported_margin_samples': minimum,
        'min_reported_margin_us': minimum / 122.88,
        'min_margin_after_delay1473_us': (minimum - 1473) / 122.88,
        'rx_SN_error_log_lines': data['counts']['rx SN error'],
    }

report = {
    'scope': 'Read-only audit, local design/optional calibration patch only. No remote edits, RF runs or builds.',
    'source_provenance': {
        'UE_driver_adapter_and_nr_ue_c': 'Previously read actual UE sources cached under audit_vendor_rf and audit_timing/ue.',
        'common_reorder_barrier_and_nr_ue_ru': 'Read serially from own gNB ran clone after UE SSH auth timeouts. Same upstream09c9bb9, exact equality with installed UE is not yet hash-verified.',
    },
    'observations': metrics,
    'limitations': [
        'Margin records aggregate 2000 writes, omit the final incomplete window and have no packet generation proof.',
        'Margin is checked after copying to ring, using lastFrameIdxTx * 960. LastFrameIdxTx advances after packing/clearing but before NIC burst submission.',
        'UE packet reader adds delay1473 while writer does not subtract it; existing margin overstates distance from consumed OAI labels by approximately1473 samples (11.99 us).',
        'PBCH string counters include non-failures. Exact failure text is Error decoding PBCH!; saved sync excerpts are capped, so no total PBCH failure count is inferred.',
        'RX SN, RX batch>=8 and frame-type messages share a40-message budget reset after>20000 RX packets. Quiet SN logs do not demonstrate gap-free RX.',
        'The recorded workers93/haswell94 windows have no upper-write late events, despite PBCH failures. This rules out attributing every failure to those measured upper-write deadlines, not all possible UE packet-time failures.',
    ],
    'actor_chronology': [
        {'source': 'executables/nr-ue.c:962', 'fact': 'Main RX reads waveform, records current CLOCK_REALTIME, computes TX timestamp3 slots ahead minus first-symbol, N_TA_offset and timing_advance. Deadline is one OFDM symbol before write.'},
        {'source': 'executables/nr-ue.c:557', 'fact': 'PDCCH/DLSCH preprocessing increments ACK-slot dependency count, and main arms TX barrier with that count plus previous-slot dependency.'},
        {'source': 'executables/nr-ue.c:1041', 'fact': 'When dependency barrier opens, TX job is queued to UL actor indexed by slot; defaults2 UL/4 DL actors, unless CLI override.'},
        {'source': 'executables/nr-ue.c:438', 'fact': 'processSlotTX joins next-slot barrier BEFORE phy_procedures_nrUE_TX and RU_write. It does not serialize completion of PHY generation or RF writes between the2 actors.'},
        {'source': 'common/utils/barrier/barrier.c:29', 'fact': 'Barrier invokes callback under its default mutex. Default callback queues actor; num_ul_actors0 would instead execute TX inline under this lock.'},
        {'source': 'radio/COMMON/common_lib.c:163', 'fact': 'Reorder queue stores existing TX buffer pointers, timestamps and lengths without copying IQ. RF writer is serialized by mutex_write; enqueued call can return nsamps before actual adapter write.'},
        {'source': 'radio/COMMON/common_lib.c:187', 'fact': 'Queued writes are drained when within100 samples of nextTS; max20 entries. Delayed queue can retain pointers into reusable OAI TX ring. This is a hypothesis until enqueue age/depth measured.'},
        {'source': 'executables/nr-ue-ru.c:448', 'fact': 'RU normalizes first RX timestamp and adds it on TX. Migrated adapter already normalizes hardware epoch, so RU firstTS normally0; no demonstrated duplicate epoch subtraction.'},
    ],
    'driver_chronology': {
        'constants': {'frame_samples': 1228800, 'packet_samples': 960, 'packets_per_frame': 1280, 'lead_packets': 16, 'lead_us': 125, 'batch_max': 64, 'batch_radio_span_us': 500},
        'rx': 'DATA packet q writes2 channels at (q mod1280)*960, then updates lastFrameIdxRx even after missing/regressed sequence. OAI waits for newest timestamp then copies requested ring range; a sequence gap is not zeroed or marked invalid.',
        'tx': 'For each RX q, prepare TX q+16; payload starts at ((q+16)*960+D) modF, so expected OAI generation is (q+16)*960+D. Packet metadata serializes low16 sequence bits by protocol.',
        'wrap': 'Cross-frame TX copies ring prefix into contiguous apron afterF before packing. Post-pack memset clears tail+apron, not actual ring prefix. D1473 crossing uses447 tail+513 prefix; D1460 uses460 tail+500 prefix.',
        'clear_race': 'The UE zeroes transmitted payload after packing. OAI write can overlap this clear; generation published only after writer memcpy is insufficient to exclude cleared fresh waveform.',
        'poll_hypothesis': 'Backlogged64-packet batch spans500us but response lead is125us. Submission at batch end can violate radio deadline even with early OAI IQ. Need per-bank nonempty-gap/batch-copy+submit timing before changing burst limit.',
    },
    'diagnostic_design_default_off': {
        'order': ['RX packet completeness', 'UE poll timing', 'TX generation with explicit clear/apron state', 'Optional actor/reorder queue timing only if lower data implicates upper chain'],
        'RX_completeness': {
            'env': 'DPDKRF_UE_RX_GENERATION_DIAG=1; unset costs branch only',
            'data': 'One atomic64 state per960-sample packet slot in bank0:1280 entries,10KiB. Encode absolute RX q+1 with writing/valid phase; one RX producer for this bank.',
            'publish_hooks': 'dpdkrf_lib.c before both RX memcpy calls mark writing(q); publish valid(q) release after both channel copies and before lastFrameIdxRx update.',
            'read_hooks': 'OAI_IF trx_dpdkrf_read after timestamp wait, before first memcpy snapshot every packet intersecting requested absolute [rx_stamps_old,rx_stamps_old+nsamps). Snapshot again after both wrapped memcpy segments, before advancing cursor.',
            'classification': 'Expected q=floor(absolute sample/960); snapshot before/after identifies never-written, stale previous generation, future overwritten generation, in-progress write and changed-during-copy. Validate physical offset equals absolute timestamp modF, report mismatch separately.',
            'cost': 'Typical61440-sample read touches64 or65 entries; approximately128000 acquire loads/s per snapshot. No IQ scan, no IQ mutation, no per-sample tags.',
            'report': 'Per~1s calls/packets and bad-category counts; first2 details per category with absolute expected/actual q and signed delta. Separate presync/reacquire/business windows by timestamp.',
        },
        'TX_generation': {
            'env': 'DPDKRF_UE_TX_GENERATION_DIAG=1; design only, not implemented',
            'data': 'Probe physical ring grid STEP240:5120 probes. Use atomic label plus atomic transition-version/active-writer/active-clear/collision flags (~80KiB total). All state transitions increment version; do not rely on timestamp alone (duplicate publication ABA).',
            'writer': 'Mark covered probes WRITING before each writer memcpy segment; publish absolute OAI sample label and finish transition after copies. Respect actual physical destination and wrapped mapping, not merely T modulo assumption. Two RF calls are normally serialized by common reorder mutex.',
            'packet': 'For packet wire time t=q*960, physical start=(t+D)%F. Probe relative0=(240-start%240)%240, then +240,+480,+720 within960; expected label=t+D+relative. Capture initial states BEFORE apron prefix-copy, capture again after payload pack BEFORE zero clear. Fresh requires stable version, valid exact label and no active/collision flags.',
            'clear': 'Bracket memset with active-clear transitions on ONLY actual main-ring probes touched by memset; apron is a copy, not main prefix. Any writer/clear overlap latches collision conservatively. Finish clear marks payload cleared unless a concurrent newer publication makes the result uncertain; never call uncertain fresh. State uses CAS so clearing cannot silently overwrite newer publication.',
            'apron': 'Check prefix source state before apron copy and again after packet pack. Post-copy prefix publication cannot retroactively validate old apron data. Do not mark main prefix CLEARED for crossing packet because actual code clears apron instead.',
            'categories': 'fresh, never-written, old-generation, future-generation, cleared, writing, changed, write-clear-collision; no waveform edits.',
            'cost_caution': 'At128k packets/s four probes can require several million atomic operations/s once writer/clear transitions included. Measure off/on poll maximum and TCP; RX-only diagnostic first is safer and more informative for PBCH.',
        },
        'actor_reorder_optional': 'Time from TX job barrier readiness to actor start, PHY finish, RU_write invocation, reorder enqueue/dequeue, actual adapter entry/return. Aggregate timestamps/queue depth/oldest age and deadline slack without per-slot printing; log >1ms/>5ms/>10ms separately. Verify actual UE common source before patching.',
    },
    'delay1460_single_factor': {
        'artifacts': ['patch_ue_delay_override.py', 'vendor_rf_ue_delay.h'],
        'default': 1473, 'allowed': [1460,1473],
        'proof': 'Installed supplier UE lib mov immediate0x5b4 at0x709d=1460; rebuilt source active assignment1473. See diagnostic_delay_audit_20261113.json.',
        'direction': 'UE reader addsD but writer does not subtractD: lowering1473 to1460 shifts same OAI sample13 samples later on RF (~0.105794us).',
        'unchanged': 'Original UE writer addressing, gNB delay93, lead16, ring length, sample rate, gains, RX shifts, actors, all wire packet bytes except intended sample timing.',
        'validation': 'Stop RF, apply local guarded patch on UE, rebuild once. Same patched lib baseline env1473 then1460; measure UL PUCCH DTX/PUSCH SNR/TA, PBCH errors and TCP. No predicted direct PBCH improvement. Revert env/default to1473 or SHA-guard exact source rollback.',
        'status': 'Local source transformation preview passed; no remote deployment/build performed by this agent.',
    },
}
(folder / 'ue_deadline_and_diagnostic_design.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(json.dumps({'saved': str(folder / 'ue_deadline_and_diagnostic_design.json'), 'observations': metrics}, indent=2))
