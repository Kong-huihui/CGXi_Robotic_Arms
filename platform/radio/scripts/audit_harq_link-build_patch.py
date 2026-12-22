"""Build local metadata-only HARQ patches; never writes remote or live source."""
import difflib
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HEADER = 'common/utils/nr/nr_harq_link_diag.h'
FILES = {
    'openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c': ('ue', 'UE_CRC', 12),
    'openair2/LAYER2/NR_MAC_UE/nr_ue_procedures.c': ('ue', 'UE_MAC', 12),
    'openair1/SCHED_NR_UE/pucch_uci_ue_nr.c': ('ue', 'UE_GEN', 12),
    'openair1/PHY/NR_TRANSPORT/pucch_rx.c': ('gnb', 'GNB_PHY', 6),
    'openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_uci.c': ('gnb', 'GNB_MAC', 6),
}


def once(text, old, new):
    assert text.count(old) == 1, (old[:100], text.count(old))
    return text.replace(old, new, 1)


def ue_crc_block(config, dlsch, cw, tag, crc):
    block = '''
  if (CONFIG->k1_feedback && __atomic_load_n(&nr_hq_state.enabled, __ATOMIC_RELAXED)) {
    const int hq_slots = ue->frame_parms.slots_per_frame;
    const int hq_ack_abs = proc->nr_slot_rx + CONFIG->k1_feedback + proc->frame_rx * hq_slots;
    const int hq_frame = (hq_ack_abs / hq_slots) % 1024;
    if (nr_harq_link_selected(hq_frame)) {
      nr_harq_link_event_t hq = nr_harq_link_event(TAG, hq_frame, hq_ack_abs % hq_slots, DLSCH->rnti);
      hq.pid = CONFIG->harq_process_nbr; hq.cw = CW;
      hq.dl_frame = proc->frame_rx; hq.dl_slot = proc->nr_slot_rx;
      hq.rv = DLSCH->cw_info.rv; hq.mcs = DLSCH->cw_info.mcs;
      hq.crc = CRC; hq.k1 = CONFIG->k1_feedback;
      hq.tbs_bits = DLSCH->cw_info.TBS; hq.iter_limit = DLSCH->max_ldpc_iterations;
EXTRA_SEGMENTS
      nr_harq_link_emit(&hq);
    }
  }
'''.replace('CONFIG', config).replace('DLSCH', dlsch).replace('CW', cw).replace('CRC', crc).replace('TAG', tag)
    return block.replace('EXTRA_SEGMENTS',
                         '      hq.segments = dl_harq->C; hq.done_segments = dl_harq->processedSegments;' if tag == 'HQ_UE_CRC' else '')


def change(name, original):
    role, site, cpu = FILES[name]
    include = f'#define OAI_HARQ_DIAG_SITE "{site}"\n#define OAI_HARQ_DIAG_CPU {cpu}\n#include "{HEADER}"\n'
    first_include = original.index('#include ')
    text = original[:first_include] + include + original[first_include:]
    if site == 'UE_CRC':
        block = ue_crc_block('dlsch_config', 'dlsch', 'cw_idx', 'HQ_UE_CRC', 'harq_process->decodeResult')
        block = block.replace('ue->', 'phy_vars_ue->').replace('dl_harq->', 'harq_process->')
        anchor = '  if (harq_process->decodeResult) {\n    LOG_D(PHY, "%d.%d DLSCH received ok \\n", proc->frame_rx, proc->nr_slot_rx);'
        text = once(text, anchor, block + anchor)
        error = ue_crc_block('dlsch_config', 'dlsch', 'cw_idx', 'HQ_UE_DECODE_EARLY_RETURN', '-1')
        error = error.replace('ue->', 'phy_vars_ue->')
        anchor = '      LOG_E(PHY, "nr_segmentation.c: too many segments %d, A %d\\n", harq_process->C, TB_parameters.A);\n'
        text = once(text, anchor, anchor + error)
        anchor = '    LOG_E(PHY, "nrLDPC_coding_decoder returned an error: %d\\n", ret_decoder);\n'
        text = once(text, anchor, anchor + error)
    elif site == 'UE_MAC':
        anchor = '  LOG_D(NR_MAC,\n        "Setting harq_status for harq_id %d, dl %d.%d, sched ul %d.%d fb time %d total dai %d\\n",'
        block = '''  if (nr_harq_link_selected(current_harq->ul_frame)) {
    nr_harq_link_event_t hq = nr_harq_link_event(HQ_UE_DCI, current_harq->ul_frame, current_harq->ul_slot, mac->crnti);
    hq.pid = harq_id; hq.cw = cw_id; hq.dai = current_harq->dai_cumul;
    hq.bit = current_harq->dai_cumul - 1; hq.dl_frame = frame; hq.dl_slot = slot;
    hq.ndi = current_harq->last_ndi; hq.k1 = data_toul_fb;
    nr_harq_link_emit(&hq);
  }
'''
        text = once(text, anchor, block + anchor)
        anchor = '            int dai_index = current_harq->dai_cumul - 1;\n'
        block = '''            if (nr_harq_link_selected(frame)) {
              nr_harq_link_event_t hq = nr_harq_link_event(HQ_UE_ACK, frame, slot, mac->crnti);
              hq.pid = dl_harq_pid; hq.cw = code_word; hq.dai = current_harq->dai_cumul;
              hq.bit = dai_index; hq.ready = current_harq->ack_received;
              hq.ack = current_harq->ack_received ? current_harq->ack : 0;
              hq.ndi = current_harq->last_ndi;
              nr_harq_link_emit(&hq);
            }
'''
        text = once(text, anchor, anchor + block)
        anchor = '  return 0;\n}\n\nstatic int find_pucch_resource_set('
        block = '''  if (pucch->n_harq > 0 && pucch_pdu->format_type == 0 && nr_harq_link_selected(frame)) {
    nr_harq_link_event_t hq = nr_harq_link_event(HQ_UE_CONFIG, frame, slot, rnti);
    hq.n_harq = pucch->n_harq; hq.payload = (int)pucch->ack_payload;
    hq.sr = pucch->n_sr ? pucch->sr_payload : 0; hq.format = pucch_pdu->format_type;
    hq.mcs = pucch_pdu->mcs; hq.prb = pucch_pdu->prb_start;
    hq.symbol = pucch_pdu->start_symbol_index; hq.initial_cs = pucch_pdu->initial_cyclic_shift;
    nr_harq_link_emit(&hq);
  }
'''
        text = once(text, anchor, block + anchor)
    elif site == 'UE_GEN':
        anchor = '          nr_generate_pucch0(txdataF, &ue->frame_parms, tx_amp, nr_slot_tx, pucch_pdu);\n'
        block = '''          if (nr_harq_link_selected(proc->frame_tx)) {
            nr_harq_link_event_t hq = nr_harq_link_event(HQ_UE_GEN, proc->frame_tx, nr_slot_tx, pucch_pdu->rnti);
            hq.format = 0; hq.mcs = pucch_pdu->mcs; hq.prb = pucch_pdu->prb_start;
            hq.symbol = pucch_pdu->start_symbol_index; hq.amp = tx_amp;
            hq.initial_cs = pucch_pdu->initial_cyclic_shift;
            nr_harq_link_emit(&hq);
          }
'''
        text = once(text, anchor, anchor + block)
    elif site == 'GNB_PHY':
        anchor = '\n}\n//*****************************************************************//\nvoid nr_decode_pucch1('
        block = '''
  if (pucch_pdu->bit_len_harq > 0 && nr_harq_link_selected(frame)) {
    for (int hq_bit = 0; hq_bit < uci_pdu->harq.num_harq; hq_bit++) {
      nr_harq_link_event_t hq = nr_harq_link_event(HQ_GNB_PHY, frame, slot, pucch_pdu->rnti);
      hq.bit = hq_bit; hq.n_harq = uci_pdu->harq.num_harq;
      hq.ack = uci_pdu->harq.harq_list[hq_bit].harq_value == 0;
      hq.confidence = no_conf; hq.snr10 = SNRtimes10; hq.threshold10 = gNB->pucch0_thres;
      hq.maxpos = maxpos; hq.corr10 = xrtmag_dBtimes10; hq.next_corr10 = xrtmag_next_dBtimes10;
      hq.prb = pucch_pdu->prb_start; hq.symbol = pucch_pdu->start_symbol_index;
      hq.initial_cs = pucch_pdu->initial_cyclic_shift; hq.format = 0;
      nr_harq_link_emit(&hq);
    }
  }
'''
        text = once(text, anchor, block + anchor)
    elif site == 'GNB_MAC':
        anchor = '      bool success = harq_value == 0 && harq_confidence == 0;\n'
        block = '''      if (nr_harq_link_selected(frame)) {
        nr_harq_link_event_t hq = nr_harq_link_event(HQ_GNB_MAC, frame, slot, UE->rnti);
        hq.pid = pid; hq.bit = harq_bit; hq.n_harq = uci_01->harq.num_harq;
        hq.ack = harq_value == 0; hq.confidence = harq_confidence;
        hq.ready = success; hq.round = harq->round; hq.mcs = harq->sched_pdsch.mcs;
        nr_harq_link_emit(&hq);
      }
'''
        text = once(text, anchor, anchor + block)
        # This exact branch appears in F0/1 and F2/3/4; instrument only first F0/1 branch.
        anchor = '      if (!harq) {\n        LOG_E(NR_MAC, "UE %04x: Could not find a HARQ process at %4d.%2d!\\n", UE->rnti, frame, slot);'
        block = '''      if (!harq) {
        if (nr_harq_link_selected(frame)) {
          nr_harq_link_event_t hq = nr_harq_link_event(HQ_GNB_MAC_MISSING, frame, slot, UE->rnti);
          hq.bit = harq_bit; hq.ack = harq_value == 0; hq.confidence = harq_confidence;
          nr_harq_link_emit(&hq);
        }
        LOG_E(NR_MAC, "UE %04x: Could not find a HARQ process at %4d.%2d!\\n", UE->rnti, frame, slot);'''
        assert text.count(anchor) >= 1
        text = text.replace(anchor, block, 1)
    return text


def main():
    header = (ROOT / 'nr_harq_link_diag.h').read_text(encoding='utf-8')
    patches = {role: ''.join(difflib.unified_diff([], header.splitlines(True), '/dev/null', 'b/' + HEADER))
               for role in ('gnb', 'ue')}
    manifest = []
    for name, (role, site, cpu) in FILES.items():
        source = ROOT / ('actual_ue_source' if role == 'ue' and (ROOT / 'actual_ue_source' / name).exists() else 'source') / name
        before = source.read_text(encoding='utf-8')
        after = change(name, before)
        target = ROOT / 'preview' / role / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(after, encoding='utf-8', newline='\n')
        patches[role] += ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                                    'a/' + name, 'b/' + name, n=4))
        manifest.append({'file': name, 'role': role, 'site': site, 'collector_cpu': cpu,
                         'before_sha256': hashlib.sha256(before.encode()).hexdigest(),
                         'after_sha256': hashlib.sha256(after.encode()).hexdigest()})
    for role, patch in patches.items():
        (ROOT / (role + '-harq-link.patch')).write_text(patch, encoding='utf-8', newline='\n')
        target = ROOT / 'preview' / role / HEADER
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(header, encoding='utf-8', newline='\n')
    (ROOT / 'source-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps({'files': len(manifest), 'patches': {k: len(v) for k, v in patches.items()}}))


if __name__ == '__main__':
    main()
