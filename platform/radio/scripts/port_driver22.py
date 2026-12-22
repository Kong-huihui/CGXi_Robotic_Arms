from pathlib import Path
import re,shutil
r=Path(__file__).resolve().parents[1]
target=r/'build-driver22'
target.mkdir(exist_ok=True)
(target/'OAI_IF').mkdir(exist_ok=True)
for name in ['dpdkrf_lib.c','dpdkrf_lib.h','drv_if.c','drv_if.h','OAI_IF/oai_if.c','OAI_IF/dpdkrf_if.h','OAI_IF/Makefile']:
 p=r/'driver-source'/name
 if p.exists(): shutil.copyfile(p,target/name)
p=target/'dpdkrf_lib.c';s=p.read_text()
for prefix in ['ETH_MQ_','ETH_RSS_','DEV_RX_OFFLOAD_','DEV_TX_OFFLOAD_']:
 new='RTE_'+prefix if prefix.startswith('ETH') else prefix.replace('DEV_','RTE_ETH_')
 s=re.sub(r'\b'+prefix,new,s)
s=s.replace('.max_rx_pkt_len = 9600,','.mtu = 9000,')
s=s.replace('.split_hdr_size = 0,','')
s=s.replace('RTE_ETH_RX_OFFLOAD_JUMBO_FRAME','0')
s=s.replace('struct rte_eth_dev *dev = &rte_eth_devices[idx];','')
s=s.replace('struct rte_eth_conf *conf = &dev->data->dev_conf;','struct rte_eth_conf *conf = &port_conf;')
p.write_text(s)
print('Prepared separate DPDK 22 diagnostic driver')
