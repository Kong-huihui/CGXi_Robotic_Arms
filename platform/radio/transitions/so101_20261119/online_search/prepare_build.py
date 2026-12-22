"""Prepare a one-object native UE candidate using the release's exact build recipe."""
from pathlib import Path
import hashlib,json

A=Path(__file__).resolve().parent
OLD=A.parent/'sync_headroom'
REMOTE='/home/kong/fix_oran/hardware_migration_20261113/private/so101-online-ssb-20261119-v2'
sha=lambda b:hashlib.sha256(b).hexdigest()
def emit(name,raw):
    (A/name).write_bytes(raw.encode() if isinstance(raw,str) else raw)
def replace(s,old,new):
    assert s.count(old)==1,old
    return s.replace(old,new)

def main():
    src=(OLD/'nr_initial_sync.c').read_text()
    anchor='    ssbInfo->syncRes.cell_detected = nr_search_ssb_common(&search_params);'
    integration='''    /* Decode directly into the same native PBCH/MIB path as the legacy search. */
    if (fp->nb_antennas_rx == 1 && fp->ofdm_symbol_size == BS_N && fp->nb_prefix_samples == BS_CP
        && fp->samples_per_frame == 1228800 && fp->subcarrier_spacing == 30000 && fp->Lmax == 8
        && ssbInfo->targetNidCell < 0 && ssbInfo->nFrames == 2 && getenv("DPDKRF_UE_SYNC_IQ_GAIN")) {
      bs_candidate candidates[BS_CAND];
      const int first_bin = (fp->first_carrier_offset + ssbInfo->gscnInfo.ssbFirstSC) % BS_N;
      const int count = bs_search((const int16_t *)rxdataShift[0], fp->samples_per_frame, first_bin,
                                  fp->dl_CarrierFreq, candidates);
      for (int j = 0; j < count; j++) {
        bs_candidate *candidate = &candidates[j];
        if (nr_pbch_decode(NULL, fp, ssbInfo->proc, candidate->ibar, candidate->pci, candidate->llr,
                           &ssbInfo->halfFrameBit, &ssbInfo->ssbIndex, &ssbInfo->symbolOffset,
                           &ssbInfo->pbchResult) != 0)
          continue;
        ssbInfo->nidCell = candidate->pci;
        ssbInfo->ssbOffset = candidate->pos - fp->nb_prefix_samples;
        ssbInfo->freqOffset += candidate->cfo;
        do_time_to_freq(&search_params, ssbInfo->ssbOffset);
        uint32_t rsrp = nr_ue_calculate_ssb_rsrp(fp, rxdataF[2], ssbInfo->gscnInfo.ssbFirstSC);
        ssbInfo->adjust_rxgain = TARGET_RX_POWER - (int)(10 * log10(rsrp > 0 ? rsrp : 1));
        ssbInfo->syncRes.cell_detected = true;
        LOG_I(PHY, "BLIND_SSB_CRC_OK frame=%d pci=%d ibar=%d pos=%d cfo=%d sss=%.4f dmrs=%.4f\\n",
              frame_id, candidate->pci, candidate->ibar, candidate->pos, candidate->cfo,
              candidate->sss, candidate->dmrs);
        break;
      }
      if (ssbInfo->syncRes.cell_detected)
        break;
    }
'''
    new=replace(src,anchor,integration+anchor)
    old_h=(OLD/'oai_sync_private_iq.h').read_text()
    header=old_h+'\n'+(A/'blind_ssb.h').read_text()
    emit('nr_initial_sync.c',new);emit('oai_sync_private_iq.h',header)
    prev=json.loads((OLD/'compilation-summary.json').read_bytes())
    plan=dict(operation=REMOTE,source_before_sha256=sha(src.encode()),source_candidate_sha256=sha(new.encode()),header_before_sha256=sha(old_h.encode()),header_candidate_sha256=sha(header.encode()),change='Native multi-candidate blind PSS/SSS search and PBCH DMRS ranking on the private acquisition copy, with decoded MIB and CRC returned by unchanged OAI nr_pbch_decode.')
    assert plan['source_before_sha256']==prev['source_candidate_sha256'] and plan['header_before_sha256']==prev['header_candidate_sha256']
    emit('source-plan.json',json.dumps(plan,indent=2)+'\n')
    build=(OLD/'build_isolated.py').read_text()
    build=replace(build,prev['active_main'],prev['candidate_main_sha256'])
    build=replace(build,'private/syncscale4-20261119/stage/libPHY_NR_UE.a','private/sync-headroom-20261119/stage/libPHY_NR_UE.a')
    build=replace(build,'d612c09f9551cd91f5639ec20890afbe04bf51994b130482b425ddbbea5079e5',prev['candidate_archive_sha256'])
    build=replace(build,"A/'test_scale.c','-o'","A/'test_scale.c','-lm','-o'")
    emit('build_isolated.py',build)
    test=(OLD/'test_scale.c').read_text()
    begin=test.index('{',test.index('int main('))+1
    test=test[:begin]+'''
 bs_candidate candidates[BS_CAND];int16_t quiet[2*20000]={0};
 assert(bs_search(quiet,0,3946,3350820000.,candidates)==0);
 assert(bs_search(quiet,20000,3946,3350820000.,candidates)==0);
'''+test[begin:]
    emit('test_scale.c',test)
    emit('run_build.py',replace((OLD/'run_build.py').read_text(),prev['operation'],REMOTE))
    emit('install.py',replace((OLD/'install.py').read_text(),'private/sync-headroom-20261119','private/'+REMOTE.split('/')[-1]))
if __name__=='__main__':main()
