"""Prepare private lower + adapter NIC diagnostic, no installation or RF."""
from pathlib import Path
import hashlib,json,difflib,shutil
HERE=Path(__file__).resolve().parent;BASE=HERE/'source/prach_capture_baseline';OLD=HERE/'prach_capture_candidate';OUT=HERE/'prach_nic_capture_candidate';RAW=OUT/'private'
def once(s,a,b):assert s.count(a)==1,(a,s.count(a));return s.replace(a,b)
def main():
    OUT.mkdir(exist_ok=True)
    for p in (BASE/'lower').rglob('*'):
        if p.is_file():q=RAW/'lower'/p.relative_to(BASE/'lower');q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,q)
    s=(BASE/'lower/dpdkrf_lib.c').read_text();original=s
    assert hashlib.sha256((BASE/'lower/dpdkrf_lib.c').read_bytes()).hexdigest()=='cce663819712ad8c74dba8a39fb62a6efedaea5ecf46bc5c0c3d18126a333dac'
    s=once(s,'#include "dpdkrf_lib.h"','#include "dpdkrf_lib.h"\n#include "vendor_rf_ue_nic_capture.h"')
    s=once(s,'\tstruct rte_mbuf *rx_1[BURST_SIZE];','\tint nctx_ids[BURST_SIZE];\n\tstruct rte_mbuf *rx_1[BURST_SIZE];')
    anchor='\t\t\t\t\t\ttxp[num_tx] = dpdk_dataPack(host, pBufTx, 0, txSeqN);'
    s=once(s,anchor,anchor+'''
                        nctx_ids[num_tx] = nctx_packet(rte_pktmbuf_mtod(txp[num_tx],const void *),
                          txp[num_tx]->pkt_len,txp[num_tx]->data_len,txp[num_tx]->nb_segs,
                          txSeqN,(unsigned)nn,(unsigned)sockIdx,(unsigned)((sockIdx+portExchangeFlag)&1),
                          gloopBackDataDelay,(unsigned)mm);''')
    anchor='\t\t\t\t\ttxp[num_tx] = dpdk_dataPack(host, pBufTx, 1, 0);'
    s=once(s,anchor,anchor+'\n                    nctx_ids[num_tx] = -1;')
    anchor='\t\t\t\t\tint k = rte_eth_tx_burst((sockIdx + portExchangeFlag) & 1, 0, txp, num_tx);'
    s=once(s,anchor,anchor+'''
                    if(atomic_load_explicit(&nctx_enabled,memory_order_relaxed))
                      for(int ci=0;ci<num_tx;ci++)nctx_accept(nctx_ids[ci],(unsigned)ci,(unsigned)num_tx,(unsigned)k);''')
    (RAW/'lower/dpdkrf_lib.c').write_text(s,newline='\n')
    shutil.copy2(OLD/'vendor_rf_ue_nic_capture.h',RAW/'lower/vendor_rf_ue_nic_capture.h')
    (OUT/'lower.patch').write_text(''.join(difflib.unified_diff(original.splitlines(True),s.splitlines(True),fromfile='a/dpdkrf_lib.c',tofile='b/dpdkrf_lib.c')),newline='\n')
    (RAW/'adapter').mkdir(exist_ok=True)
    for p in (BASE/'adapter').glob('*.h'):shutil.copy2(p,RAW/'adapter'/p.name)
    shutil.copy2(OLD/'dpdkrf_oai.c',RAW/'adapter/dpdkrf_oai.c')
    h=(OLD/'vendor_rf_ue_tx_capture.h').read_text();oldh=h
    h=once(h,'#include <stdatomic.h>','#include <stdatomic.h>\n#include <dlfcn.h>\nstatic int (*utxc_nic_watch)(uint64_t,unsigned);')
    h=once(h,'  int cc, flags, lower_return;','  int cc, flags, lower_return, nic_target_id;')
    h=once(h,'  utxc_dirfd=open(path,O_RDONLY|O_DIRECTORY|O_NOFOLLOW);','''  const char *nic_path=getenv("DPDKRF_UE_NIC_CAPTURE_DIR");
  if(nic_path && *nic_path) {
    utxc_nic_watch=(int (*)(uint64_t,unsigned))dlsym(RTLD_DEFAULT,"dpdkrf_nic_tx_watch");
    AssertFatal(utxc_nic_watch,"Requested NIC capture lower API missing\\n");
  }
  utxc_dirfd=open(path,O_RDONLY|O_DIRECTORY|O_NOFOLLOW);''')
    h=once(h,'  struct utxc_record *r=&utxc_records[utxc_produced];','  struct utxc_record *r=&utxc_records[utxc_produced];\n  r->nic_target_id=utxc_nic_watch?utxc_nic_watch(hardware_ts,nsamps):-1;')
    h=once(h,'\\"lower_return\\":%d,\\"copied_after_lower_return\\"','\\"lower_return\\":%d,\\"nic_target_id\\":%d,\\"copied_after_lower_return\\"')
    h=once(h,'r->cc,r->flags,r->lower_return);','r->cc,r->flags,r->lower_return,r->nic_target_id);')
    (RAW/'adapter/vendor_rf_ue_tx_capture.h').write_text(h,newline='\n')
    (OUT/'adapter-header.patch').write_text(''.join(difflib.unified_diff(oldh.splitlines(True),h.splitlines(True),fromfile='v1/vendor_rf_ue_tx_capture.h',tofile='v2/vendor_rf_ue_tx_capture.h')),newline='\n')
    for rel in ['lower/vendor_rf_ue_nic_capture.h','adapter/vendor_rf_ue_tx_capture.h']:shutil.copy2(RAW/rel,OUT/Path(rel).name)
    files={p.relative_to(OUT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.rglob('*') if p.is_file() and p.name!='manifest.json'}
    (OUT/'manifest.json').write_text(json.dumps({'files':files,'max_writes':16,'max_packets':128,'points_per_write':8,'max_packet_copy_bytes':128*8256,'lower_waveform_or_sequence_changed':False,'default':'both capture envs unset: no allocation/exporter; no payload capture','export':'normal exit only; acceptance is not airtime proof'},indent=2)+'\n')
    print(json.dumps({k:v for k,v in files.items() if k in ['lower/dpdkrf_lib.c','lower/vendor_rf_ue_nic_capture.h','adapter/dpdkrf_oai.c','adapter/vendor_rf_ue_tx_capture.h']},indent=2))
if __name__=='__main__':main()
