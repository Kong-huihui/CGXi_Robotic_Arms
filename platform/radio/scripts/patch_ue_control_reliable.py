"""Offline/default preview; applies only with explicit --apply to specified root.

Does not build or start RF. Fresh backup creation refuses overwrite.
"""
from pathlib import Path
import argparse,hashlib,json,re,shutil

ADAPTER_HELPER=r'''
/* Optional lower-driver barrier; no ABI-layout change. */
#include <dlfcn.h>
static void ue_control_barrier(openair0_config_t *cfg,const char *phase) {
  const char *mode=getenv("DPDKRF_UE_CTRL_RELIABLE");
  if(!mode || !strcmp(mode,"0")) return;
  AssertFatal(!strcmp(mode,"1"),"Invalid DPDKRF_UE_CTRL_RELIABLE\n");
  fflush(stdout); /* Publish cold-path request logs before the verified-state record. */
  typedef int (*barrier_t)(const char *,int64_t,int64_t,int,int,int,int,unsigned);
  barrier_t barrier=(barrier_t)dlsym(RTLD_DEFAULT,"dpdkrf_ue_control_barrier");
  AssertFatal(barrier,"Reliable UE control symbol absent from lower driver\n");
  int ok=barrier(phase,(int64_t)cfg->rx_freq[0],(int64_t)cfg->tx_freq[0],
                 g_rate,(int)cfg->rx_gain[0],(int)cfg->tx_gain[0],31,5000);
  AssertFatal(ok==0,"UE hardware control state not verified (%s)\n",phase);
}
'''

def driver(s):
 assert 'vendor_rf_ue_control.h' not in s
 s=s.replace('#include <stdint.h>','#include <stdint.h>\n#include <stdatomic.h>',1)
 s=s.replace('static int gCtrlRecvCnt = 0;','static _Atomic unsigned gCtrlRecvCnt = 0;')
 anchor='static PC_MSG_SET_HW gDpdkCtrl[128];\nstatic int gCtrlSendCnt = 0;'
 assert s.count(anchor)==1
 s=s.replace(anchor,'')
 anchor='void dpdk_callback_update_ctrl_by_hw(void *pData)'
 s=s.replace(anchor,'static PC_MSG_SET_HW gDpdkCtrl[128];\nstatic _Atomic unsigned gCtrlSendCnt = 0;\n#include "vendor_rf_ue_control.h"\n\n'+anchor,1)
 anchor='    memcpy(&gDpdkCtrlRx[gCtrlRecvCnt % 128], pData, sizeof(PC_MSG_SET_HW));'
 assert s.count(anchor)==1
 s=s.replace(anchor,'''    PC_MSG_SET_HW aligned_ack;
    if (uec_enabled()) {
        /* Ethernet/IP/UDP42 + control8 puts pData at offset50, not8-aligned. */
        memcpy(&aligned_ack,pData,sizeof(aligned_ack));
        pData=&aligned_ack;
        if (!uec_accept(&aligned_ack)) return;
    }
'''+anchor,1)
 anchor='void *dpdk_callback_check_ctrl(uint64_t rxSeqN)\n{'
 assert s.count(anchor)==1
 s=s.replace(anchor,anchor+'\n    if (uec_enabled()) return uec_tick(rxSeqN);',1)
 # Protect all setters with one producer lock and release publication. Poll never locks.
 start=s.index('void setCtrlMsg(');end=s.index('////////////////////////////////////////////////////////////////////////////////////////////////',start)
 pre,body,post=s[:start],s[start:end],s[end:]
 ptr='PC_MSG_SET_HW *pp = &gDpdkCtrl[gCtrlSendCnt % 128];'
 body=body.replace(ptr,'PC_MSG_SET_HW *pp = uec_begin();')
 original='''void setCtrlMsg(PC_MSG_SET_HW *msg)
{
    if (msg == NULL)
        memset(&gDpdkCtrl[gCtrlSendCnt % 128], 0, sizeof(PC_MSG_SET_HW));
    else
        memcpy(&gDpdkCtrl[gCtrlSendCnt % 128], msg, sizeof(PC_MSG_SET_HW));'''
 replaced='''void setCtrlMsg(PC_MSG_SET_HW *msg)
{
    PC_MSG_SET_HW *pp = uec_begin();
    if (msg == NULL)
        memset(pp, 0, sizeof(PC_MSG_SET_HW));
    else
        memcpy(pp, msg, sizeof(PC_MSG_SET_HW));'''
 assert original in body;body=body.replace(original,replaced,1)
 body=re.sub(r'(?m)^(\s*)gCtrlSendCnt\+\+;',r'\1uec_publish();',body)
 start=body.index('void setDataRate(');end=body.index('int getDataRate(',start)
 rate=body[start:end]
 anchor='    }\n    return;'
 assert rate.count(anchor)==1
 rate=rate.replace(anchor,'    } else uec_cancel();\n    return;',1)
 body=body[:start]+rate+body[end:]
 return pre+body+post

def adapter(s):
 assert 'ue_control_barrier' not in s
 anchor='int g_rate = 1;';assert s.count(anchor)==1
 s=s.replace(anchor,anchor+'\n'+ADAPTER_HELPER,1)
 anchor='    trx_dpdkrf_set_trig(device, 0, 0, 0, 0, 0, 0);'
 assert s.count(anchor)==1
 s=s.replace(anchor,anchor+'\n    ue_control_barrier(openair0_cfg,"startup");',1)
 start=s.index('int trx_dpdkrf_set_freq(');end=s.index('int trx_dpdkrf_set_osc(',start)
 block=s[start:end]
 anchor='    trx_dpdkrf_setFreq((int64_t)openair0_cfg->rx_freq[0], (int64_t)openair0_cfg->tx_freq[0], 0);'
 assert block.count(anchor)==1
 block=block.replace(anchor,anchor+'\n    ue_control_barrier(openair0_cfg,"frequency");',1)
 return s[:start]+block+s[end:]

def packet(s):
 # Control packets used to copy7680bytes from a424byte struct, including adjacent
 # queue memory. Reliable mode gives exactly the struct plus deterministic padding.
 assert 'UE_CTRL_PAYLOAD_BOUNDS' not in s
 anchor='static struct rte_mbuf *dpdk_dataPack('
 assert s.count(anchor)==1
 s=s.replace(anchor,'static int ue_ctrl_packet_reliable;\n'+anchor,1)
 anchor='int dpdk_mainloop(__attribute__((unused)) void *arg)\n{'
 assert s.count(anchor)==1
 s=s.replace(anchor,anchor+'\n    const char *ctrl_mode=getenv("DPDKRF_UE_CTRL_RELIABLE");\n    ue_ctrl_packet_reliable=ctrl_mode && !strcmp(ctrl_mode,"1");',1)
 anchor='\t\trte_memcpy(pData, buf[0], host->nSampPerPack * 4 * 2);'
 assert s.count(anchor)==1
 s=s.replace(anchor,'''        /* UE_CTRL_PAYLOAD_BOUNDS: preserve fixed wire size, only control body. */
        if(ue_ctrl_packet_reliable) {
            size_t bytes=host->nSampPerPack*4*2;
            if(bytes<sizeof(PC_MSG_SET_HW)) rte_exit(EXIT_FAILURE,"UE control payload too short\\n");
            memset(pData,0,bytes);
            rte_memcpy(pData,buf[0],sizeof(PC_MSG_SET_HW));
        } else {
'''+anchor+'''
        }''',1)
 anchor='\t\t\t\t\t\tdpdk_callback_update_ctrl_by_hw((void *)pData);'
 assert s.count(anchor)==1
 s=s.replace(anchor,'''                        if (rte_pktmbuf_data_len(rxp[i]) >= HEADER_LEN_FOR_UDP+USER_CTRL_INFO_BYTES+sizeof(PC_MSG_SET_HW))
'''+anchor+'''
                        else rte_exit(EXIT_FAILURE,"UE truncated control reply\\n");''',1)
 return s

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--apply',action='store_true');a=p.parse_args()
 files={'driver-source/dpdkrf_v4/linux_drv/drv_if.c':driver,
        'driver-source/dpdkrf_v4/linux_drv/dpdkrf_lib.c':packet,
        'ran/radio/DPDKRF/dpdkrf_oai.c':adapter}
 out={};results={}
 for f,fn in files.items():
  raw=(a.root/f).read_bytes();new=fn(raw.decode().replace('\r\n','\n')).encode()
  results[f]=(raw,new);out[f]={'before_sha256':hashlib.sha256(raw).hexdigest(),'after_sha256':hashlib.sha256(new).hexdigest()}
 target=a.root if a.apply else a.root/'ue_control_preview'
 if a.apply:
  backup=a.root/'backup/ue-control-before-reliable';backup.mkdir(parents=True,exist_ok=False)
 for f,(raw,new) in results.items():
  if a.apply:
   b=backup/f;b.parent.mkdir(parents=True,exist_ok=True);b.write_bytes(raw)
  dest=target/f;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(new)
 shutil.copyfile(Path(__file__).with_name('vendor_rf_ue_control.h'),target/'driver-source/dpdkrf_v4/linux_drv/vendor_rf_ue_control.h')
 (target/'ue_control_patch_manifest.json').write_text(json.dumps(out,indent=2))
 print(json.dumps({'applied':a.apply,'path':str(target),'hashes':out},indent=2))
