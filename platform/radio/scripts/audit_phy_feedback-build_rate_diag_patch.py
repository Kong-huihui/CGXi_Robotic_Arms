"""Generate a default-off reporting-only patch; never deploy or operate RF."""
import difflib
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REL = 'openair2/LAYER2/NR_MAC_gNB/main.c'
source = (ROOT / 'gnb' / REL).read_text(encoding='utf-8')
anchor = 'size_t dump_mac_stats(gNB_MAC_INST *gNB, char *output, size_t strlen, bool reset_rsrp)\n'
helper = '''/* Called only under sched_lock, only at the existing radio-stat cadence.
 * No per-slot or per-PDSCH work is added. Exact value "1" enables reporting. */
static bool mac_rate_diag_is_enabled(void)
{
  static int enabled = -1;
  if (enabled < 0) {
    const char *value = getenv("OAI_MAC_RATE_DIAG");
    enabled = value && strcmp(value, "1") == 0;
  }
  return enabled != 0;
}

'''
assert source.count(anchor) == 1
preview = source.replace(anchor, helper + anchor)
anchor = '                       UE->dl_thr_ue_display / 1e6);\n    if (reset_rsrp) {'
block = '''                       UE->dl_thr_ue_display / 1e6);
    /* reset_rsrp identifies the existing 128-frame radio-log call; exclude
     * the one-second nrMAC_stats.log worker. Counters are cumulative per UE
     * context (or since clear_mac_stats), not interval rates or delivered
     * goodput. RB sums count PRBs per PDSCH, without OFDM-symbol weighting.
     * total_bytes includes MAC headers/CE/padding, only first HARQ attempts.
     * total_sdu_bytes is RLC PDU bytes (including RLC retransmissions), also
     * only first HARQ attempts. pending_bytes is the last cached RLC status,
     * not a fresh queue query. No counters are changed by this report. */
    if (reset_rsrp && mac_rate_diag_is_enabled()) {
      uint64_t retx_pdsch = 0;
      for (int i = 1; i < 8; ++i)
        retx_pdsch += stats->dl.rounds[i];
      output = st_append(output,
                         end,
                         "OAI_MAC_RATE_DIAG rnti=%04x new_pdsch=%" PRIu64
                         " retx_pdsch=%" PRIu64 " new_rb=%" PRIu32 " retx_rb=%" PRIu32
                         " tbs_bytes=%" PRIu64 " rlc_pdu_bytes=%" PRIu64
                         " rlc_pdus=%" PRIu32 " pending_cached_bytes=%" PRIu32 " bwp_rb=%d\\n",
                         UE->rnti,
                         stats->dl.rounds[0],
                         retx_pdsch,
                         stats->dl.total_rbs,
                         stats->dl.total_rbs_retx,
                         stats->dl.total_bytes,
                         stats->dl.total_sdu_bytes,
                         stats->dl.num_mac_sdu,
                         sched_ctrl->num_total_bytes,
                         UE->current_DL_BWP.BWPSize);
    }
    if (reset_rsrp) {'''
assert preview.count(anchor) == 1
preview = preview.replace(anchor, block)
p = ROOT / 'rate_preview' / REL
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(preview, encoding='utf-8', newline='\n')
patch = ''.join(difflib.unified_diff(source.splitlines(True), preview.splitlines(True),
                                  fromfile='a/' + REL, tofile='b/' + REL))
(ROOT / 'gnb-rate-diagnostic.patch').write_text(patch, encoding='utf-8', newline='\n')
design = {
    'enable': 'OAI_MAC_RATE_DIAG=1; all other values/unset disabled, cached at first radio-stat call',
    'scope': 'Reporting only; existing counters, no new hot-path work, no fresh RLC query',
    'cadence': 'One extra line per connected UE per existing 128-frame radio log (1.28s); excluded from 1s nrMAC_stats.log worker',
    'baseline_source_sha256': hashlib.sha256(source.encode()).hexdigest(),
    'patch_sha256': hashlib.sha256(patch.encode()).hexdigest(),
    'counter_reset': 'New UE context (calloc); clear_mac_stats explicitly zeros all UE mac_stats. RNTI change/reset starts a new interval series.',
    'cumulative': ['new_pdsch', 'retx_pdsch', 'new_rb', 'retx_rb', 'tbs_bytes', 'rlc_pdu_bytes', 'rlc_pdus'],
    'snapshot': ['pending_cached_bytes', 'bwp_rb'],
    'units': {
        'new_pdsch': 'rounds[0], first HARQ attempts',
        'retx_pdsch': 'sum rounds[1..7], HARQ retransmission attempts',
        'new_rb': 'uint32 PRB sum on first HARQ attempts; not PRB-symbols',
        'retx_rb': 'uint32 PRB sum on HARQ retransmission attempts; not PRB-symbols',
        'tbs_bytes': 'TB bytes on first HARQ attempt, includes MAC overhead/padding; not successful delivered bytes',
        'rlc_pdu_bytes': 'RLC PDU bytes passed to new MAC TBs, includes RLC retransmission/control overhead',
        'rlc_pdus': 'number of RLC PDUs passed to new MAC TBs (existing num_mac_sdu counter)',
        'pending_cached_bytes': 'last num_total_bytes from RLC buffer status; may predate stats and include already consumed bytes',
        'bwp_rb': 'current UE configured downlink BWP PRBs, may differ from actual scheduling BWP during common-search-space access'
    },
    'analysis': [
        'Use adjacent same-RNTI cumulative deltas and unwrapped SFN elapsed time; uint32 RB/SDU counts may wrap on long runs.',
        'Average allocated PRB per new PDSCH = delta(new_rb)/delta(new_pdsch).',
        'Scheduling attempt rate = delta(new_pdsch+retx_pdsch)/elapsed seconds.',
        'HARQ RB overhead = delta(retx_rb)/(delta(new_rb)+delta(retx_rb)).',
        'TB-versus-RLC ratio detects gross padding/CE overhead; RLC bytes are not unique IP goodput.',
        'PRB-slot utilization requires known DL-slot count; mixed slots have shorter durations and should not be treated as full slots for spectral-efficiency estimates.',
        'pending_cached is advisory; small value alone does not prove queue starvation. No empty-slot/PUCCH-failure counter is added.'
    ],
    'deployment': 'Not applied by audit agent; parent owns deployment/RF control.'
}
(ROOT / 'rate-diagnostic-design.json').write_text(json.dumps(design, indent=2), encoding='utf-8')
print('Created', ROOT / 'gnb-rate-diagnostic.patch')
