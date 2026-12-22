"""Run actual compiled old/new functions on private IQ in vendor scratch only."""
from pathlib import Path
import json,sys,shlex
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
receipt=json.loads((HERE/'scratch-test-results.json').read_text());stage=receipt['stage'];items=json.loads((HERE/'real-iq-inputs.json').read_text())['items']
c=connect('vendor_gnb');results=[]
try:
 with c.open_sftp() as s:
  for item in items:s.put(str(HERE/'private/iq'/(item['name']+'.iq16')),stage+'/'+item['name']+'.iq16')
  for item in items:
   for fo,offset in [(-513,0),(-534,12345),(-495,1228799),(-606,-12345),(0,0),(1000,27)]:
    stem=item['name']+'-fo'+str(fo)+'-offset'+str(offset);out=stage+'/'+stem
    cmd=shlex.join(['env','OAI_FO_PHASE_CONTINUOUS=1','nice','-n','15','taskset','-c','2',stage+'/fixture-normal','process',str(fo),str(offset),stage+'/'+item['name']+'.iq16',out])
    _,o,e=c.exec_command(cmd,timeout=30);stdout=o.read().decode();stderr=e.read().decode();rc=o.channel.recv_exit_status();assert rc==0,(rc,stderr)
    for kind in ['old','new']:s.get(out+'.'+kind+'.iq16',str(HERE/'private/iq'/(stem+'.'+kind+'.iq16')))
    results.append(dict(input=item['name'],fo_hz=fo,sample_offset=offset,prefix=stem,exit=rc,stdout=stdout,stderr=stderr))
 (HERE/'real-iq-execution.json').write_text(json.dumps({'stage':stage,'results':results,'RF':False,'ownUE_connected':False},indent=2)+'\n')
 print(json.dumps({'cases':len(results),'all_success':all(r['exit']==0 for r in results)}))
finally:c.close()
