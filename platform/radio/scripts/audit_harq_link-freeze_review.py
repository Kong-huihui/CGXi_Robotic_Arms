"""Write local, reviewable frozen delivery metadata. No remote operations."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent
def sha(name):
    return hashlib.sha256((root / name).read_bytes()).hexdigest()
def write(name, value):
    (root / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")

checks = json.loads((root / "frozen-syntax-and-apply-checks.json").read_text())
assert checks["exit"] == 0 and all(c["exit"] == 0 for c in checks["checks"])
assert checks["patch_sha256"] == {role: sha(f"{role}-harq-link.patch") for role in ("gnb", "ue")}
hashes = {name: sha(name) for name in ("gnb-harq-link.patch", "ue-harq-link.patch", "nr_harq_link_diag.h", "correlate.py", "build_patch.py")}
review = {
    "status": "Final source freeze deployed with explicit parent authorization. Both complete executable targets rebuilt, diagnostic default off. No RF started by this agent.",
    "completion_proof": {
        "backend": "nrLDPC_coding_segment_decoder.c:315 join_task_ans waits for all tasks. Lines 320-323 recompute processedSegments from completed decodeSuccess records before return.",
        "caller": "nr_dlsch_decoding.c:229 sets decodeResult; 231-242 check aggregate TB CRC; 244-265 reject all-zero payload. The final UE_CRC insertion immediately precedes the successful-result branch originally at line 267.",
        "early_returns": "Too-many-segments and backend nonzero return emit UE_DECODE_EARLY_RETURN with unknown CRC. They do not emit UE_CRC and cannot be confused with stale decodeResult from an earlier transport block.",
        "completion_semantics": "UE_CRC records the synchronized final PHY result, before normal caller ACK-state publication. UE_ACK independently records readiness and actual ACK value selected later by MAC. UE_GEN means PUCCH0 digital generator returned, not that IFFT, DMA, or RF transmission finished."
    },
    "feedback_time_provenance": {
        "DCI_1_0": "Current feedback_ti is supplied to set_harq_status and assigned to the current dlsch_pdu->k1_feedback (nr_ue_procedures.c:1194 in source cache).",
        "DCI_1_1": "Current DCI index selects dl_DataToUL_ACK, including existing NTN offset; the same feedback_ti is used for current HARQ state and current task k1_feedback (line 1547).",
        "CRC_time": "Uses current task dlsch_config->k1_feedback plus proc frame_rx/nr_slot_rx, modulo 1024 frames. Does not read an old HARQ feedback-frame field.",
        "K0_limit": "Existing set_harq_status has a K0-not-zero FIXME. Current lab K0=0; correlator requires DCI and CRC original DL frame/slot equality, so unsupported nonzero-K0 disagreements remain incomplete.",
        "wrap": "Test covers DL 1023.18 plus K1=5 at 20 slots/frame becoming feedback 0.3. Repeated radio keys across 10.24s cycles require calibrated host clock offsets. No unique-key fallback without calibration."
    },
    "bit_mapping": {
        "ordering": "UE get_downlink_ack collects DAI-ordered bits low-first then reverse_bits. GNB HARQ index i maps to config payload bit (nHARQ-1-i).",
        "PUCCH0_one_bit": "Sequence selectors no-SR [0,6], positive-SR [3,9].",
        "PUCCH0_two_bits": "Sequence selectors no-SR [0,3,9,6], positive-SR [1,4,10,7].",
        "tested": "Synthetic tests cover two-bit reverse ordering, positive SR, wrong UE sequence, and inconsistent PHY/MAC outcomes."
    },
    "field_semantics": {
        "mcs": "UE_CRC and GNB_MAC mcs means DL coding MCS. UE_CONFIG and UE_GEN mcs means PUCCH0 cyclic-shift sequence selector; readable output labels generation selector CS.",
        "retained": "Current task MCS, TBS bits, RV, configured LDPC iteration limit, final decodeResult, C, and processedSegments.",
        "removed": "All optional shared UE rx_power_avg_dB, n0_power_avg_dB, wideband_cqi_avg snapshots removed. No added unsynchronized reads of these global measurements.",
        "iterations": "last_iteration_cnt is max-1 on success/max on failure in this implementation and is not a measured count, so it is omitted."
    },
    "bounded_instrumentation": {
        "default_off": "Cached flag load/branch only at sites; constructor getenv. No added threads, FDs, clocks, event writes, or producer atomics when off. Static BSS remains.",
        "on": "512 slots per translation unit; 160-byte event and 168-byte aligned slot (86016 bytes for slots). One strong CAS claim, no retry/wait/allocation/I/O on producers. A selected accepted event reads CLOCK_MONOTONIC_RAW once.",
        "collectors": "Two GNB collectors CPU6, three UE collectors CPU12, explicitly CFS nice19. Formatting/write occurs only in collectors. Status every second includes attempted/accepted/dropped/read/output_errors.",
        "loss": "Queue contention/full state yields explicit drops. Shutdown can lose the tail; require later status covering analyzed interval or at least one second flush. Missing evidence never establishes absent ACK."
    },
    "verification": {
        "source": "frozen-syntax-and-apply-checks.json: initial five-TU syntax check on GNB mirror, then actual-source hash and git apply --check plus full executable target builds on both hosts. Actual UE patch preserves existing LLR diagnostics. deployment-{gnb,ue}.json holds final build/source/dependency evidence.",
        "UE_gate": "Completed during parent-authorized RF-off window. Actual UE source differs from mirror only by pre-existing DPDKRF_LLR_DIAG; final patch preserves it. Only nr-uesoftmodem and nr-softmodem outputs changed, runtime libraries and protected AMP/pipeline/driver sources unchanged.",
        "queue": "reviewed-selftest.json validates current 160-byte event layout with ASAN/UBSAN, eight producer threads, 16000 attempts, saturation/concurrent drain and no torn/duplicate/lost accepted records. Final enum rename/source relocation does not alter queue code.",
        "collector": "final-selftests.json validates unchanged collector CPU/policy/nice, disabled one-thread/no-event behavior and enabled drain before metadata layout reduction.",
        "correlator": "correlator-selftest.json: 11 synthetic checks passed; fixture-readable.txt is synthetic, not RF evidence."
    },
    "remaining_limits": [
        "PUCCH0 one/two HARQ bits, SISO codeword0 only. Other formats or ambiguous/missing events remain incomplete.",
        "CRC success plus correct ready ACK plus completed PUCCH generation and GNB DTX/NACK identifies a feedback-path failure, not uniquely its RF/driver/timing/decoder cause.",
        "CRC failure identifies UE decode-path failure; it does not by itself establish RF corruption.",
        "Sparse SFN%128 sampling cannot establish the frequency of failures in unsampled frames. Collector overhead must be checked against a diagnostic-off same-binary baseline."
    ],
    "sha256": hashes,
}
write("selfreview.json", review)
design = {
    "status": review["status"],
    "enable": "OAI_HARQ_LINK_DIAG=1 in the supervised modem environment; exact string only.",
    "sampling": "Actual feedback SFN%128==0 at all sites; per-task CRC derives the feedback key from current RX frame/slot and current DCI K1.",
    "scope": "SISO codeword0, PUCCH0 one/two HARQ bits.",
    "architecture": review["bounded_instrumentation"],
    "cadence": "Typically about 19 GNB and 38 UE event lines/second averaged across current TDD traffic, clustered in one 10ms frame per 1.28s. Every TU emits one status line/second. No per-slot hot-path printf.",
    "sites": json.loads((root / "source-manifest.json").read_text()),
    "verification": review["verification"],
    "deployment_commands": {
        "gnb": "cd /home/yuzhuo/fix_oran/hardware_migration_20261113/ran && git apply --check /ABS/gnb-harq-link.patch && git apply /ABS/gnb-harq-link.patch && cmake --build build-dpdkrf --target nr-softmodem -j2",
        "ue": "cd /home/kong/fix_oran/hardware_migration_20261113/ran && git apply --check /ABS/ue-harq-link.patch && git apply /ABS/ue-harq-link.patch && cmake --build build-dpdkrf --target nr-uesoftmodem -j2",
        "exact_object_targets": ["PHY_NR_UE/nr_dlsch_decoding", "NR_L2_UE/nr_ue_procedures", "SCHED_NR_UE_LIB/pucch_uci_ue_nr", "PHY_NR_NO_AVX_256/pucch_rx", "L2_NR/gNB_scheduler_uci"],
        "control": "Parent only, RF off first. Preserve source/binary hashes. Apply-check actual UE tree. Build full listed executable targets and record actual pipeline macro. Allow at least 1s collector flush before stop. Do not infer producer loss from a missing event without collector status."
    },
    "analysis": {
        "command": "python audit_harq_link/correlate.py --gnb GNB_RADIO_LOG --ue UE_RADIO_LOG --gnb-clock-offset-s GNB_AHEAD --ue-clock-offset-s UE_AHEAD --output RESULT.json",
        "clocks": "Positive offset means host clock ahead common reference. Actual cross-host matching requires calibrated offsets. Offsets only disambiguate 10.24s repetitions of the same radio key; within-host ordering uses MONOTONIC_RAW.",
        "meaning": review["remaining_limits"],
        "field_semantics": review["field_semantics"]
    },
    "patch_sha256": checks["patch_sha256"],
    "sha256": hashes,
    "superseded": "pre_selfreview and earlier pipe/shared-power-snapshot artifacts are historical only. Current authoritative source checks: frozen-syntax-and-apply-checks.json; review: selfreview.json."
}
write("design-and-deployment.json", design)
write("frozen-delivery.json", {"sha256": hashes, "source_sites": design["sites"], "verified_checks": checks, "actual_UE_apply_check": "passed on actual UE before authorized deployment", "deployed": True, "enabled": False, "RF_started_by_agent": False, "deployment_evidence": ["deployment-gnb.json", "deployment-ue.json"]})
print(json.dumps({"sha256": hashes, "written": ["selfreview.json", "design-and-deployment.json", "frozen-delivery.json"]}, indent=2))
