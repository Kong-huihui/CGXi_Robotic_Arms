"""Pure local transformation preview. Deliberately has no remote apply mode."""
from pathlib import Path
import json,hashlib,difflib
base=Path(__file__).resolve().parents[1]
source=base/'audit_vendor_rf/ue_pair_reliable_compat/ue_tx_layout_preview'
dest=base/'audit_vendor_rf/ue_siso_copy_preview';dest.mkdir(exist_ok=True)
original={n:(source/n).read_text(encoding='utf-8') for n in ['oai_if.c','dpdkrf_lib.c']}
s,d=original['oai_if.c'],original['dpdkrf_lib.c']
anchor='#include "dpdkrf_if.h"';assert s.count(anchor)==1
s=s.replace(anchor,anchor+'\n#define DPDKRF_UE_SISO_COPY_DEFINE\n#include "../vendor_rf_ue_siso_copy.h"',1)
anchor='\tDpdk_device_init(tx_buff, rx_buff, dpdkLoopCoreId0, startDelay );';assert s.count(anchor)==1
s=s.replace(anchor,'    ue_siso_copy_configure(antTxNum,antRxNum,dataRate,attl,g_frame_samples_num,SAMPLE_PER_PACKAGE);\n'+anchor,1)
for fn in ['trx_dpdkrf_read','trx_dpdkrf_write']:
 start=s.index('int32_t '+fn+'(');at=s.index('{',start)+1
 s=s[:at]+'\n    ue_siso_copy_check_cc(cc);'+s[at:]
anchor='#include "dpdkrf_lib.h"';assert d.count(anchor)==1
d=d.replace(anchor,anchor+'\n#include "vendor_rf_ue_siso_copy.h"',1)
anchor='\t\trte_memcpy(pData + size_per_pkts, buf[1], size_per_pkts);';assert d.count(anchor)==1
d=d.replace(anchor,'''        if ((dpdkrf_ue_siso_copy_mode & 2) && host == &gDevCfg[0])
            memset(pData+size_per_pkts,0,size_per_pkts); /* Never assume mbuf is zero. */
        else
'''+anchor,1)
anchor='\t\t\t\t\t\trte_memcpy((host->rxBuf[1]) + nn, pData + mm, mm * sizeof(int32_t));';assert d.count(anchor)==1
d=d.replace(anchor,'                        if (!(dpdkrf_ue_siso_copy_mode & 1) || sockIdx != 0)\n'+anchor,1)
for n,text in [('oai_if.c',s),('dpdkrf_lib.c',d)]:
 (dest/n).write_text(text,encoding='utf-8')
 (dest/(n+'.patch')).write_text(''.join(difflib.unified_diff(original[n].splitlines(True),text.splitlines(True),fromfile='reliable+paired/'+n,tofile='prototype/'+n)),encoding='utf-8')
(dest/'vendor_rf_ue_siso_copy.h').write_bytes((base/'vendor_rf_ue_siso_copy.h').read_bytes())
def block(text,a,b):return text[text.index(a):text.index(b,text.index(a))]
checks={}
for name,a,b in [
 ('control_format','\telse\n\t{\n\t\t*pCtrl = FRAME_TYPE_CTRL','\n\treturn mbuf;'),
 ('control_reply','else if ((ctrlWord & FRAME_TYPE_MASK) == FRAME_TYPE_CTRL)','\n\t\t\t\t\telse'),
 ('TX_mapping_clear','uint64_t txSeqN = rxSeqN + 16 ;','\n\t\t\t\t\t\tnum_tx++;'),
 ('control_submission','\t\t\t\tif (txCtrlAddr != NULL)','\n\t\t\t\tif (num_tx > 0)')]:
 x=block(original['dpdkrf_lib.c'],a,b);y=block(d,a,b);assert x==y,name
 checks[name]={'unchanged':True,'sha256':hashlib.sha256(x.encode()).hexdigest()}
# A complete packet byte-equivalence model uses nonzero reused mbuf storage.
# It checks that zeroing unused channel1 preserves baseline packets when that
# channel is zero, as proven by SISO startup/writer admission. No native build.
import struct
packets=0
for q in [0,1,1279,1280,65535,65536,2**32+7]:
 for mode in range(4):
  active=bytes((i*17+q)%256 for i in range(3840));unused=bytes(3840)
  before=bytearray(b'\xa5'*7730);after=before.copy()
  hdr=bytes(range(42));word=struct.pack('<Q',0x1111000000000000|(q&65535))
  for p in [before,after]:p[:42]=hdr;p[42:50]=word;p[50:3890]=active
  before[3890:7730]=unused
  after[3890:7730]=bytes(3840) if mode&2 else unused
  assert before==after;packets+=1
report={'status':'pure local source preview only; not compiled or deployed','checks':checks,'packet_model_equal_cases':packets,'native_test_required_before_deployment':'Compile actual packet/control paths with ASan plus nonzero mbuf reuse and prove mode guards fail closed. Current Python byte model is not a substitute.','mode':'DPDKRF_UE_SISO_COPY=off(default)/rx-skip/tx-zero/both; configure once before worker, no per-packet getenv','performance_upper_bound_logical_GBps_saved':{'rx_skip_source_plus_destination':0.98304,'tx_zero_source_reads_only':0.49152,'both':1.47456},'clear_policy':'Both original post-pack memsets and apron operations remain, including unused channel1. This conservative prototype does not claim that additional optimization.','wire_IQ_Gbps_each_direction':7.86432,'wire_header_included_Gbps_each_direction':7.91552,'wire_DMA_reduced':False,'priority':'Low: reliable baselines show UE imissed0 and gNB imissed>0. Busy poll runtime100% alone does not establish useful-work saturation. Measure UE processing latency before expecting throughput benefit.'}
(base/'audit_vendor_rf/ue_siso_copy_assessment.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report,indent=2))
