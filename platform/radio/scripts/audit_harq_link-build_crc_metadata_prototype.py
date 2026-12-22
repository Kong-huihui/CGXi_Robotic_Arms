"""Local-only extension of the joined UE CRC trace; no protocol/data-path changes."""
import difflib,hashlib,json
from pathlib import Path
from build_patch import change
HERE=Path(__file__).resolve().parent;OUT=HERE/'crc_metadata';OUT.mkdir(exist_ok=True)
HEADER='common/utils/nr/nr_harq_link_diag.h'
SOURCE='openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'
before_header=(HERE/'stride31/nr_harq_link_diag.h').read_text()
assert hashlib.sha256(before_header.encode()).hexdigest()=='0a33d3eeddd85c0aa76bb544fd0bac94795865849c48f5ea559f9d545f9e500a'
before_source=change(SOURCE,(HERE/'actual_ue_source'/SOURCE).read_text())
old_manifest=json.loads((HERE/'source-manifest.json').read_text())
assert hashlib.sha256(before_source.encode()).hexdigest()==next(x['after_sha256']for x in old_manifest if x['file']==SOURCE)
fields={
 'dl_rb_start':'dlsch_config->start_rb','dl_rb_count':'TB_parameters.nb_rb',
 'dl_bwp_start':'dlsch_config->BWPStart','dl_bwp_size':'dlsch_config->BWPSize',
 'dl_symbol_start':'dlsch_config->start_symbol','dl_symbol_count':'dlsch_config->number_symbols',
 'dmrs_mask':'dlsch_config->dlDmrsSymbPos','dmrs_type':'dlsch_config->dmrsConfigType',
 'dmrs_cdm_groups':'dlsch_config->n_dmrs_cdm_groups','dmrs_symbol_count':'dmrs_length','dmrs_re_per_prb_symbol':'nb_re_dmrs',
 'dl_layers':'TB_parameters.nb_layers','dl_qm':'TB_parameters.Qm',
 'ldpc_bg':'TB_parameters.BG','ldpc_z':'TB_parameters.Z','ldpc_k':'TB_parameters.K','ldpc_f':'TB_parameters.F',
 'coded_g':'TB_parameters.G','cb_e':'TB_parameters.E','cb_e2':'TB_parameters.E2','first_cb_e2':'TB_parameters.first_rE2',
 'decoder_r':'TB_parameters.R','decoder_r2':'TB_parameters.R2','tbslbrm':'TB_parameters.tbslbrm',
 'first_rx':'TB_parameters.d_to_be_cleared','dl_round':'harq_process->DLround','target_code_rate':'cw_info->targetCodeRate',
}
declarations='\n#ifdef OAI_HARQ_DIAG_CRC_META\n  /* TU-local event extension, compiled only into the UE CRC collector. */\n'
for name in fields:declarations+='  int32_t '+name+';\n'
declarations+='  uint32_t cb_ok_mask;\n  int32_t cb_bitmap_n;\n#endif\n'
anchor='  int32_t tbs_bits, segments, done_segments, iter_limit;\n'
assert before_header.count(anchor)==1
after_header=before_header.replace(anchor,anchor+declarations,1)
after_header=after_header.replace('" iter_limit=%d\\n",','" iter_limit=%d",',1)
print_extra='''#ifdef OAI_HARQ_DIAG_CRC_META
  if (e->tag == HQ_UE_CRC && n > 0 && n < (int)sizeof(row)) {
    n += snprintf(row + n, sizeof(row) - n,
'''
items=list(fields)
for i in range(0,len(items),4):print_extra+='        "'+''.join(' '+name+'=%d'for name in items[i:i+4])+'"\n'
print_extra+='        " cb_ok_mask=%"PRIu32" cb_bitmap_n=%d",\n'
for i in range(0,len(items),4):print_extra+='        '+', '.join('e->'+name for name in items[i:i+4])+',\n'
print_extra+='''        e->cb_ok_mask, e->cb_bitmap_n);
  }
#endif
  if (n > 0 && n < (int)sizeof(row) - 1) {
    row[n++] = '\\n';
    row[n] = '\\0';
  } else if (n >= (int)sizeof(row) - 1) {
    n = sizeof(row); /* Count a truncated record; never emit an unterminated line. */
  }
'''
anchor='      e->tbs_bits, e->segments, e->done_segments, e->iter_limit);\n  nr_hq_output(row, n);'
assert after_header.count(anchor)==1
after_header=after_header.replace(anchor,anchor.replace('  nr_hq_output(row, n);',print_extra+'  nr_hq_output(row, n);'),1)
after_source=before_source.replace('#define OAI_HARQ_DIAG_SITE "UE_CRC"\n','#define OAI_HARQ_DIAG_SITE "UE_CRC"\n#define OAI_HARQ_DIAG_CRC_META 1\n',1)
anchor='      hq.segments = harq_process->C; hq.done_segments = harq_process->processedSegments;\n'
assert after_source.count(anchor)==1
extra='''      /* nrLDPC_coding_decoder has joined every task before this point.
       * TB_parameters is this invocation's stack object. A set bit means the
       * backend's decodeSuccess[r], not proof that unset bits independently failed:
       * one exhausted segment can set a shared abort and prevent other completions.
       * E/E2 and first_rE2 exactly reconstruct the backend's E for every CB.
       */
'''
for name,value in fields.items():extra+='      hq.'+name+' = '+value+';\n'
extra+='''      hq.cb_ok_mask = 0;
      hq.cb_bitmap_n = TB_parameters.C < 32 ? TB_parameters.C : 32;
      for (int hq_r = 0; hq_r < hq.cb_bitmap_n; ++hq_r)
        if (TB_parameters.decodeSuccess[hq_r])
          hq.cb_ok_mask |= UINT32_C(1) << hq_r;
'''
after_source=after_source.replace(anchor,anchor+extra,1)
patch='';manifest=[]
for name,before,after in ((HEADER,before_header,after_header),(SOURCE,before_source,after_source)):
    dest=OUT/'preview'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(after,newline='\n')
    baseline=OUT/'baseline'/name;baseline.parent.mkdir(parents=True,exist_ok=True);baseline.write_text(before,newline='\n')
    patch+=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),'a/'+name,'b/'+name,n=4))
    manifest.append({'file':name,'before_sha256':hashlib.sha256(before.encode()).hexdigest(),'after_sha256':hashlib.sha256(after.encode()).hexdigest()})
(OUT/'ue-crc-metadata.patch').write_text(patch,newline='\n')
design={'status':'Local prototype only; not deployed or built into modem.',
 'activation':'Existing OAI_HARQ_LINK_DIAG=1 plus selected feedback frame. Default OFF; no new runtime switch, thread, locking, or shared library ABI.',
 'cost':'Only selected normal UE CRC records read <=32 decodeSuccess booleans after backend join. Other TUs retain original160-byte event layout via compile-time TU-local OAI_HARQ_DIAG_CRC_META. No IQ/LLR/payload buffer scans.',
 'fields':fields,'cb_ok_mask':'uint32 bitmap bit r is backend decodeSuccess[r]. cb_bitmap_n=min(C,32); if C>32 only first32 represented. Do not call complement a true failure bitmap because shared abort can leave uncompleted CBs.',
 'per_cb_E':'For0<=r<C, E_r=cb_e if r<first_cb_e2 else cb_e2; exact values consumed by backend. E2/R2 unused if first_cb_e2==C. E_min/max and sums derive offline.',
 'rate_units':'target_code_rate uses existing cw_info.targetCodeRate integer /10240; decoder_r/r2 are decoder rate selector IDs, not physical code rate.',
 'first_rx':'Recorded from per-TB d_to_be_cleared snapshot, equivalent to original first_rx==1, avoiding another shared HARQ read.',
 'geometry':'dl_rb_start is relative to dl_bwp_start; dl_rb_count is actual decoder number_rbs. dmrs_type follows OAI0/1 enum; dmrs_mask usesOFDM-symbol bits; dmrs_re_per_prb_symbol excludes multiplication by dmrs_symbol_count.',
 'join_proof':'nrLDPC_coding_segment_decoder.c join_task_ans precedes recomputed processedSegments and decoder return. In caller metadata is after TBCRC/all-zero rejection; early returns remain unknown and get no extended metadata.',
 'limits':['DecodeSuccess is backend return status before caller TB CRC/all-zero rejection, not CRC truth for arbitrary all-zero outputs.','No actual per-CB iteration count, abort origin/time, thread identity, LLR clipping measurement, or hardware deadline is added.','Only current main pipeline3/stride31 header is a supported patch base; do not apply to old pipeline variant.'],
 'sources':manifest,'patch_sha256':hashlib.sha256(patch.encode()).hexdigest()}
(OUT/'design.json').write_text(json.dumps(design,indent=2)+'\n')
print(json.dumps({'patch_sha256':design['patch_sha256'],'files':manifest},indent=2))
