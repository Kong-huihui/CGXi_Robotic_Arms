"""Generate a default-off preview against the exact deployed mbuf candidate."""
from pathlib import Path
import difflib,hashlib,json
ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent/'mbuf_reuse/prototype-dpdkrf_lib.c'
old=BASE.read_text(encoding='utf-8')
assert hashlib.sha256(BASE.read_bytes()).hexdigest()=='d862b3ae6cf8da953bee7a8b6a80d563bae4a167778e87595935a35355be54f2'
def one(s,a,b):
    assert s.count(a)==1,(a,s.count(a))
    return s.replace(a,b,1)
new=one(old,'#include "vendor_rf_rx_mbuf_reuse.h"','#include "vendor_rf_rx_mbuf_reuse.h"\n#include "vendor_rf_tx_zero_cache.h"')
new=one(new,'\tmbuf->pkt_len = SAMPLE_PER_PACKAGE * 4 + PHY_PACKEGE_HEADER_LEN;',
    '    struct dpdkrf_zero_state *zero_state=dpdkrf_zero_prepare(mbuf,ctrlFlag==0);\n\tmbuf->pkt_len = SAMPLE_PER_PACKAGE * 4 + PHY_PACKEGE_HEADER_LEN;')
new=one(new,'            memset(pData,0,SAMPLE_PER_PACKAGE * 4); /* Every reused mbuf explicitly zeroed. */\n        else\n\t\trte_memcpy(pData, buf[0], SAMPLE_PER_PACKAGE * 4);',
    '            dpdkrf_zero_payload(zero_state,pData,(unsigned)ant);\n        else {\n            dpdkrf_zero_invalidate(zero_state); /* Active bank may contain any IQ. */\n\t\trte_memcpy(pData, buf[0], SAMPLE_PER_PACKAGE * 4);\n        }')
new=one(new,'\t\t*pCtrl = FRAME_TYPE_CTRL;','\t\t*pCtrl = FRAME_TYPE_CTRL;\n        dpdkrf_zero_invalidate(zero_state); /* CTRL shares TX pool and dirties payload. */')
new=one(new,'static int dpdk_init_device(int portNum)\n{','static int dpdk_init_device(int portNum)\n{\n    const int zero_cache=dpdkrf_zero_configure();\n    if (zero_cache && portNum!=1) rte_exit(EXIT_FAILURE,"TX zero cache requires exactly one gNB port\\n");')
call='\t\thost->tx_mp = rte_pktmbuf_pool_create(name, 40960, 512, 0, 9746 + 128, 0);'
new=one(new,call,'        if (zero_cache)\n            host->tx_mp = rte_pktmbuf_pool_create(name, 40960, 512, DPDKRF_ZERO_PRIV_SIZE, 9746 + 128, 0);\n        else\n'+call)
needle='\t\tstruct rte_eth_dev_info dev_info;'
new=one(new,needle,'        dpdkrf_zero_initialize_pool(host->tx_mp);\n\n'+needle)
assert call in new # OFF retains original call, parameters and data-room size.
(ROOT/'prototype-dpdkrf_lib.c').write_text(new,encoding='utf-8',newline='\n')
(ROOT/'tx-zero-cache-default-off.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/dpdkrf_lib.c',tofile='b/dpdkrf_lib.c')),encoding='utf-8',newline='\n')
manifest={'baseline_source_sha256':hashlib.sha256(BASE.read_bytes()).hexdigest(),
    'baseline_library_sha256':'997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8',
    'prototype_sha256':hashlib.sha256((ROOT/'prototype-dpdkrf_lib.c').read_bytes()).hexdigest(),
    'header_sha256':hashlib.sha256((ROOT/'vendor_rf_tx_zero_cache.h').read_bytes()).hexdigest(),
    'env':'DPDKRF_GNB_TX_ZERO_CACHE=1','default':'off','deployed':False,
    'off_pool_call_preserved_verbatim':True,'tx_pool_private_on_bytes':64,
    'RX_pool_and_queue_descriptors_unchanged':True,'RX_reuse_incompatible':True,
    'sticky_fallback':'Any unexpected mbuf guard disables all subsequent cached skips before original writes.'}
(ROOT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps(manifest,indent=2))
