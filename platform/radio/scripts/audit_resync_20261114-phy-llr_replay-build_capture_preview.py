"""Generate a local review patch from an immutable cached source, not production."""
from pathlib import Path
import difflib
import hashlib
import json

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
origin=ROOT/'audit_vendor_rf/quantization_own_ue_source/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'
before=origin.read_text()
after=before.replace('#define OAI_HARQ_DIAG_SITE', '#include "common/utils/nr/nr_private_llr_capture.h"\n#define OAI_HARQ_DIAG_SITE',1)
anchor='  if (harq_process->decodeResult) {\n    // We search only a reccuring OAI error'
assert after.count(anchor)==1
after=after.replace(anchor,'''  bool private_llr_tb_crc_ok = false;
  if (atomic_load_explicit(&plc_state.enabled, memory_order_relaxed))
    private_llr_tb_crc_ok = harq_process->decodeResult;
  if (harq_process->decodeResult) {
    // We search only a reccuring OAI error''',1)
anchor='  if (harq_process->decodeResult) {\n    LOG_D(PHY, "%d.%d DLSCH received ok '
assert after.count(anchor)==1
hook='''  if (atomic_load_explicit(&plc_state.enabled, memory_order_relaxed)
      && TB_parameters.d_to_be_cleared && TB_parameters.rv_index == 0
      && TB_parameters.C <= PLC_CB_MAX && dlsch_config->mcs_table == 0
      && cw_info->mcs >= 19 && cw_info->mcs <= 21) {
    plc_metadata_t m = {
      .G=G, .A=TB_parameters.A, .BG=TB_parameters.BG, .C=TB_parameters.C,
      .K=TB_parameters.K, .Z=TB_parameters.Z, .F=TB_parameters.F,
      .Qm=TB_parameters.Qm, .layers=TB_parameters.nb_layers,
      .mcs=TB_parameters.mcs, .mcs_table=dlsch_config->mcs_table,
      .target_code_rate_x10=cw_info->targetCodeRate, .nb_rb=number_rbs,
      .rb_start=dlsch_config->start_rb, .symbol_start=dlsch_config->start_symbol,
      .symbol_count=dlsch_config->number_symbols, .dmrs_mask=dlsch_config->dlDmrsSymbPos,
      .dmrs_cdm_groups=dlsch_config->n_dmrs_cdm_groups, .tbslbrm=TB_parameters.tbslbrm,
      .max_iterations=TB_parameters.max_ldpc_iterations, .first_rE2=TB_parameters.first_rE2,
      .frame=proc->frame_rx, .slot=proc->nr_slot_rx, .rnti=dlsch->rnti,
      .harq_pid=harq_pid, .cw=cw_idx, .feedback_k1=dlsch_config->k1_feedback,
      .DLround=harq_process->DLround, .first_rx=harq_process->first_rx, .rv=cw_info->rv,
      .input_shift=0, .online_processed_segments=harq_process->processedSegments,
      .clear_soft_history=TB_parameters.d_to_be_cleared,
      .online_tb_crc_ok=private_llr_tb_crc_ok,
      .online_zero_pdu_rejected=private_llr_tb_crc_ok && !harq_process->decodeResult,
      .accepted=harq_process->decodeResult
    };
    for (unsigned r=0; r<m.C; r++) {
      m.E[r]=r<TB_parameters.first_rE2?TB_parameters.E:TB_parameters.E2;
      m.R[r]=r<TB_parameters.first_rE2?TB_parameters.R:TB_parameters.R2;
      m.completed[r]=TB_parameters.decodeSuccess[r];
    }
    plc_offer(&m, dlsch_llr);
  }

'''
after=after.replace(anchor,hook+anchor,1)
relative='openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'
header='common/utils/nr/nr_private_llr_capture.h'
preview=HERE/'capture_preview'/relative
preview.parent.mkdir(parents=True,exist_ok=True);preview.write_text(after,encoding='utf-8',newline='\n')
headertext=(HERE/'nr_private_llr_capture.h').read_text()
target=HERE/'capture_preview'/header;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(headertext,encoding='utf-8',newline='\n')
patch=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),'a/'+relative,'b/'+relative))
patch+=''.join(difflib.unified_diff([],headertext.splitlines(True),'/dev/null','b/'+header))
(HERE/'private-llr-capture-candidate.patch').write_text(patch,encoding='utf-8',newline='\n')
(HERE/'capture-source-proof.json').write_text(json.dumps({'status':'LOCAL_REVIEW_CANDIDATE_NOT_DEPLOYED',
 'baseline':str(origin.relative_to(ROOT)), 'baseline_sha256':hashlib.sha256(origin.read_bytes()).hexdigest(),
 'preview_sha256':hashlib.sha256(after.encode()).hexdigest(),'patch_sha256':hashlib.sha256(patch.encode()).hexdigest(),
 'insertion':'Normal joined completion after global TB CRC and zero-PDU rejection, before final status/return.',
 'does_not_modify':['CRC outcome','ACK/HARQ semantics','LDPC ABI','soft-combine buffers','input LLR values','radio configuration'],
 'remaining_gates':['Current production source hash/apply check and full translation-unit compile not yet performed.',
  'Own main/source/library/PID identity and capture provenance must be bound by a future launcher.',
  'Default-off candidate; no RF capture has been executed.',
  'After-copy ACK timing is instrumented. First-two-per-outcome sampling is biased.']},indent=2)+'\n',encoding='utf-8')
print(json.dumps({'patch_bytes':len(patch),'preview_sha256':hashlib.sha256(after.encode()).hexdigest()}))
