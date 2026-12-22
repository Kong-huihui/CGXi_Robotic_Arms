from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from remote_ops import connect
import sys,re
cases=sys.argv[1:] or ['clean102','quiet103','clean104']
assert all(re.fullmatch('[A-Za-z0-9_-]+',case) for case in cases)
def collect(role):
 c=connect(role);s=c.open_sftp();root='/home/'+('yuzhuo' if role=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113/private/'
 try:
  for case in cases:
   d=Path('private_snapshots')/'recent'/case/role;d.mkdir(parents=True,exist_ok=True)
   for f in ['radio.log','manifest.json','session.json','upf-buffer.json','upf-affinity.json','thread-tuning-gtp2.json','thread-tuning-timer6.json','thread-tuning-pdcp12.json','control-verification.json','pdcp-verification.json','reference-v2-verification.json','mbuf-reuse-verification.json','tx-zero-cache-verification.json','rlc-poll-verification.json','rx-burst-verification.json','rx-burst-final-verification.json','ul-outcome-verification.json','ul-outcome-final.json','ul-table-verification.json','ul-table-final.json','continuity-memory.jsonl','continuity-memory-summary.json','continuity-memory-ready.json','runtime_tuning.json']:
    try:
     _,o,e=c.exec_command('sudo -n cat '+root+case+'/'+f,timeout=20)
     data=o.read(); error=e.read(); code=o.channel.recv_exit_status()
     if code==0:(d/f).write_bytes(data)
    except FileNotFoundError:pass
  return role+' copied'
 finally:s.close();c.close()
with ThreadPoolExecutor(max_workers=2) as p:print(list(p.map(collect,['gnb','ue'])))
