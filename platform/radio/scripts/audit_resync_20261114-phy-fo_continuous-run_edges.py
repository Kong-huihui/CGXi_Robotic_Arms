from pathlib import Path
import json,sys,shlex
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
receipt=json.loads((HERE/'scratch-test-results.json').read_text());stage=receipt['stage'];c=connect('vendor_gnb');builds={};tests=[]
def run(cmd):
 _,o,e=c.exec_command(shlex.join(cmd),timeout=90);a=o.read().decode();b=e.read().decode();return dict(exit=o.channel.recv_exit_status(),stdout=a,stderr=b)
try:
 with c.open_sftp() as s:s.put(str(HERE/'edge_fixture.c'),stage+'/edge_fixture.c')
 for kind in ['normal','sanitized']:
  cmd=[x.replace(stage+'/fixture.c',stage+'/edge_fixture.c').replace(stage+'/fixture-'+kind,stage+'/edge-'+kind) for x in receipt['commands'][kind]]
  builds[kind]=run(cmd);assert builds[kind]['exit']==0,builds[kind]
  for mode in ['0','1']:
   r=run(['env','OAI_FO_PHASE_CONTINUOUS='+mode,'ASAN_OPTIONS=detect_leaks=0:abort_on_error=1','UBSAN_OPTIONS=halt_on_error=1','nice','-n','15','taskset','-c','2',stage+'/edge-'+kind]);assert r['exit']==0,r
   tests.append(dict(kind=kind,mode=mode,**r))
 result={'builds':builds,'tests':tests,'production_changed':False,'RF':False,'ownUE_connected':False,'limit':'Original int64->int timestamp narrowing retained. Adjacent-call tests avoid INT wrap; this is not global timestamp continuity proof.'}
 (HERE/'edge-tests.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 print(json.dumps(result,indent=2))
finally:c.close()
