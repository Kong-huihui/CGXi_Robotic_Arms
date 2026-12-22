"""Repeat the controlled e6 radio profile with explicit experimental variations.

The default profile reached115Mbps/60s and100.3Mbps/300s; these measurements
do not promise every future window will exceed100Mbps. Every run records its
actual hardware state, routes and receiver throughput, and stops both radios.
"""
import argparse
import json
from pathlib import Path
import runpy
import sys

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('name')
p.add_argument('--seconds',type=int,default=60)
p.add_argument('--congestion',choices=['bbr','cubic'],default='bbr')
p.add_argument('--streams',type=int,default=1)
p.add_argument('--tx-backoff',type=int,choices=range(26,37),default=26)
p.add_argument('--rx-post-shift',type=int,choices=range(5),default=1)
p.add_argument('--fixed-rx-shift',type=int,choices=[1])
p.add_argument('--software-fo',action='store_true')
ceiling=p.add_mutually_exclusive_group()
ceiling.add_argument('--mcs-ceiling',type=int,choices=range(29),default=19)
ceiling.add_argument('--no-mcs-ceiling',dest='mcs_ceiling',action='store_const',const=None)
p.add_argument('--ldpc-input-shift',type=int,choices=[0,1])
p.add_argument('--ldpc-iterations',type=int,choices=[8,12,16])
p.add_argument('--pdcp-reordering-ms',type=int,choices=[100,200])
p.add_argument('--ue-pdcp-cpu12',action='store_true')
p.add_argument('--gnb-poll-rr',action='store_true')
p.add_argument('--gnb-reuse-rx-mbuf',action='store_true')
p.add_argument('--gnb-tx-zero-cache',action='store_true')
p.add_argument('--reference-reliable-v2',action='store_true',help='Registered reference UE comparison; requires explicit no-HARQ-trace and no own decoder options')
p.add_argument('--gnb-reference',action='store_true',help='Registered supplier gNB/current I/O with own reliable e6 UE; requires no-MCS-ceiling and no-HARQ-trace')
p.add_argument('--no-mac-rate-diag',action='store_true',help='Disable rate diagnostic for matched reference control')
p.add_argument('--no-harq-trace',action='store_true')
p.add_argument('--dry-run',action='store_true')
a=p.parse_args()
assert a.name and all(c.isalnum() or c in '-_' for c in a.name)
assert 10<=a.seconds<=600 and 1<=a.streams<=8
if a.reference_reliable_v2:
    assert a.no_harq_trace and a.ldpc_input_shift is None and a.ldpc_iterations is None and a.pdcp_reordering_ms is None and not a.ue_pdcp_cpu12 and not a.software_fo
if a.software_fo:
    assert a.fixed_rx_shift == 1 and not a.reference_reliable_v2
if a.gnb_reference:
    assert a.no_harq_trace and a.mcs_ceiling is None, 'Reference gNB requires explicit no-HARQ-trace and no-MCS-ceiling'
    assert not a.reference_reliable_v2 and not a.software_fo and not a.gnb_reuse_rx_mbuf and not a.gnb_poll_rr
    assert a.pdcp_reordering_ms is None, 'Reference gNB keeps its original bearer configuration'
assert not (a.gnb_tx_zero_cache and a.gnb_reuse_rx_mbuf)
args=[a.name,'--measure-seconds',str(a.seconds),'--congestion',a.congestion,
      '--streams',str(a.streams),'--upf-buffer']
for profile in ['rlc6','pdcp6','gtp2','timer6','uerxnormal']+(['uepdcp12'] if a.ue_pdcp_cpu12 else [])+(['gnbpollrr'] if a.gnb_poll_rr else []):
    args+=['--thread-profile',profile]
args+=['--radio-options','--driver','rebuilt','--dpdk-haswell','--siso-copy-mode','both',
       '--mac-rate-diag','--burst-tx','--tx-backoff',str(a.tx_backoff),'--rx-shift',str(a.fixed_rx_shift if a.fixed_rx_shift is not None else 2),
       '--ue-wide-cpus','--force-dl-64qam',
       '--ue-control-reliable','--ue-aligned-tx-layout','--ue-worker-profile','e6','--attach-wait','90']
if a.fixed_rx_shift is None: args+=['--rx-after-sync-shift',str(a.rx_post_shift)]
if a.software_fo: args+=['--ue-software-fo','--cont-fo-comp','1']
if not a.no_harq_trace: args+=['--harq-link-diag','--harq-link-stride','31']
if a.reference_reliable_v2: args+=['--ue-reference','--reference-reliable-v2']
if a.gnb_reference: args+=['--gnb-reference','--reference-current-io']
if a.gnb_reference or a.no_mac_rate_diag: args.remove('--mac-rate-diag') # Reference has no rate diagnostic.
if a.gnb_reuse_rx_mbuf: args+=['--gnb-reuse-rx-mbuf']
if a.gnb_tx_zero_cache: args+=['--gnb-tx-zero-cache']
for flag,value in [('--dl-max-mcs',a.mcs_ceiling),('--ue-ldpc-input-shift',a.ldpc_input_shift),
                   ('--ue-ldpc-iterations',a.ldpc_iterations),('--pdcp-reordering-ms',a.pdcp_reordering_ms)]:
    if value is not None: args+=[flag,str(value)]
print(json.dumps({'entrypoint':'run_controlled_case.py','arguments':args}),flush=True)
if not a.dry_run:
    path=Path(__file__).with_name('run_controlled_case.py')
    sys.argv=[str(path),*args]
    runpy.run_path(str(path),run_name='__main__')
