"""Generate an isolated prototype; never touches remote or shared driver files."""
from pathlib import Path
import difflib
import hashlib
import json

ROOT=Path(__file__).resolve().parent
before=(ROOT/'current-dpdkrf_lib.c').read_text(encoding='utf-8')
after=before
def replace(old,new,count=1):
    global after
    assert after.count(old)==count,(old[:100],after.count(old),count)
    after=after.replace(old,new)

replace('#include "vendor_rf_siso_copy.h"', '#include "vendor_rf_siso_copy.h"\n#include "vendor_rf_rx_mbuf_reuse.h"')
replace('static struct rte_mbuf *dpdk_dataPack(struct ST_DEV_CFG *host, int32_t **buf, int ctrlFlag, uint64_t seqN)',
        'static struct rte_mbuf *dpdk_dataPack(struct ST_DEV_CFG *host, int32_t **buf, int ctrlFlag, uint64_t seqN, struct rte_mbuf *reuse)')
replace('\tstruct rte_mbuf *mbuf = rte_pktmbuf_alloc(host->tx_mp);',
        '\tstruct rte_mbuf *mbuf = reuse ? reuse : rte_pktmbuf_alloc(host->tx_mp);\n'
        '    if (reuse) rte_pktmbuf_reset(mbuf); /* Clear RX/offload metadata; preserve RX pool ownership. */')
replace('    const int control_only = getenv("DPDKRF_CONTROL_ONLY") != NULL;',
        '    const int control_only = getenv("DPDKRF_CONTROL_ONLY") != NULL;\n'
        '    const int reuse_rx_mbuf = dpdkrf_rx_reuse_configure();\n'
        '    int reuse_first_reported = 0; /* Sole poll producer; no cross-thread sharing. */')
replace('\t\t\t\tfor (int i = 0; i < num_recvd; i++)\n\t\t\t\t{',
        '\t\t\t\tfor (int i = 0; i < num_recvd; i++)\n\t\t\t\t{\n'
        '                    int rx_queued_for_tx = 0;')
replace('                        if (!control_only) {\n                            if (dpdkrf_gen_enabled',
        '                        if (!control_only) {\n'
        '                            /* RX ring copy and all packet metadata reads above are complete. */\n'
        '                            struct rte_mbuf *candidate = reuse_rx_mbuf &&\n'
        '                                dpdkrf_rx_reuse_eligible(rxp[i], host->rx_mp) ? rxp[i] : NULL;\n'
        '                            if (reuse_rx_mbuf && !reuse_first_reported)\n'
        '                                dpdkrf_rx_reuse_report_first(&reuse_first_reported,rxp[i],host->rx_mp,candidate != NULL);\n'
        '                            if (dpdkrf_gen_enabled')
replace('dpdk_dataPack(host,pBufTx,0,txSeqN)', 'dpdk_dataPack(host,pBufTx,0,txSeqN,candidate)',2)
replace('                            } else txp[num_tx]=dpdk_dataPack(host,pBufTx,0,txSeqN,candidate);',
        '                            } else txp[num_tx]=dpdk_dataPack(host,pBufTx,0,txSeqN,candidate);\n'
        '                            rx_queued_for_tx = candidate != NULL;')
replace('\t\t\t\t\trte_pktmbuf_free(rxp[i]);',
        '                    /* Reused DATA ownership is now in txp: unsent tail frees it,\n'
        '                     * or accepted TX completion returns it to its original RX pool. */\n'
        '\t\t\t\t\tif (!rx_queued_for_tx) rte_pktmbuf_free(rxp[i]);')
replace('dpdk_dataPack(host, pBufTx, 1, 0)', 'dpdk_dataPack(host, pBufTx, 1, 0, NULL)')
replace('\t\tstruct rte_eth_conf *conf = &dev->data->dev_conf;',
        '\t\tstruct rte_eth_conf *conf = &dev->data->dev_conf;\n'
        '        if (dpdkrf_rx_reuse_requested() && (conf->txmode.offloads & DEV_TX_OFFLOAD_MBUF_FAST_FREE))\n'
        '            rte_exit(EXIT_FAILURE, "RX mbuf reuse requires mixed-pool-safe TX freeing\\n");')

# The packet-fill statements themselves stay byte-for-byte identical.
old_fill=before[before.index('\tmbuf->pkt_len ='):before.index('\n#define BURST_SIZE')]
new_fill=after[after.index('\tmbuf->pkt_len ='):after.index('\n#define BURST_SIZE')]
assert old_fill==new_fill
assert after.count('if (!rx_queued_for_tx) rte_pktmbuf_free(rxp[i]);')==1
preview=ROOT/'prototype-dpdkrf_lib.c';preview.write_bytes(after.encode('utf-8'))
patch=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile='a/dpdkrf_lib.c',tofile='b/dpdkrf_lib.c'))
header=(ROOT/'vendor_rf_rx_mbuf_reuse.h').read_text()
patch+=''.join(difflib.unified_diff([],header.splitlines(True),fromfile='/dev/null',tofile='b/vendor_rf_rx_mbuf_reuse.h'))
(ROOT/'rx-mbuf-reuse-default-off.patch').write_bytes(patch.encode())
metadata={'baseline_sha256':hashlib.sha256(before.encode()).hexdigest(),'prototype_sha256':hashlib.sha256(after.encode()).hexdigest(),
          'default':'off','env':'DPDKRF_GNB_REUSE_RX_MBUF=1','required_existing_mode':'validated gNB SISO copy mode (tx=rx=1 rate1 attl0)',
          'packet_fill_body_identical':True,'remote_deployed':False,'compiled':False}
(ROOT/'prototype-manifest.json').write_text(json.dumps(metadata,indent=2)+'\n',encoding='utf-8')
print(json.dumps(metadata))
