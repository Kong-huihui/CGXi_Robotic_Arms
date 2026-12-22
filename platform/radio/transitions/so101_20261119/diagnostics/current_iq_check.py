"""One bounded raw-IQ diagnosis with the current explicit gNB receive scaling.

Uses the registered scratch UE receiver. This is not an application or throughput acceptance.
No installed binary/library changes. Preserve the historical diagnostic script.
"""
import argparse,sys
from pathlib import Path
A=Path(__file__).resolve().parent;W=A.parent;sys.path.insert(0,str(W))
src=(W/'run_iq_inspection.py').read_text()
old="--tx-backoff 26 --force-dl-64qam --dl-max-mcs 19 --rf-plan"
new="--tx-backoff 26 --force-dl-64qam --dl-max-mcs 17 --gnb-rx-digital-shift 3 --rx-burst-limit 64 --gnb-rlc-poll-stage rlc-poll-highest-v2-ul-dci-budget01 --gnb-rlc-poll-highest --force-ul-64qam --gnb-ul-outcome-diag --ul-lower-band-only --tdd-profile dl3ul6s10 --pdcp-reordering-ms 100 --min-rxtxtime 4 --uess-al2-candidates 4 --rf-plan"
assert src.count(old)==1;src=src.replace(old,new)
src=src.replace('--gnb-rx-digital-shift 3 --rx-burst-limit 64','--gnb-rx-digital-shift 3 --rx-burst-limit 64 --verify-gnb-rx-burst --mac-rate-diag --harq-link-diag --harq-link-stride 31')
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('case',nargs='?',default='so101_iq04')
parser.add_argument('--tx-backoff',type=int,choices=[26,36],default=26)
options=parser.parse_args()
case=options.case
if options.tx_backoff!=26:
 assert src.count('--tx-backoff 26 ')==1
 src=src.replace('--tx-backoff 26 ',f'--tx-backoff {options.tx_backoff} ')
if case=='lat25_sync_iq':
 src=src.replace('--tdd-profile dl3ul6s10 --pdcp-reordering-ms 100 --min-rxtxtime 4','--tdd-profile dl5ul4 --pdcp-reordering-ms 100 --min-rxtxtime 8')
sys.argv=['run_iq_inspection.py',case,'--raw-mbuf-evidence']
exec(compile(src,str(W/'run_iq_inspection.py'),'exec'),{'__name__':'__main__'})
