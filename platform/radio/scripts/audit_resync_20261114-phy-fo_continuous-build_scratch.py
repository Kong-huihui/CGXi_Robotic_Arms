"""Isolated vendor scratch; no RF, no ownUE connection or production edit."""
from pathlib import Path
import sys,json,hashlib,shlex
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
receipt=json.loads((ROOT/'audit_resync_20261114/phy/prach_replay/build-receipt.json').read_text())
c=connect('vendor_gnb')
def run(cmd,t=120):
 _,o,e=c.exec_command(cmd,timeout=t);a=o.read().decode();b=e.read().decode();return {'exit':o.channel.recv_exit_status(),'stdout':a,'stderr':b}
try:
 r=run('mktemp -d /tmp/oran-fo-phase.XXXXXX');assert r['exit']==0
 stage=r['stdout'].strip();assert stage.startswith('/tmp/oran-fo-phase.')
 with c.open_sftp() as s:
  s.mkdir(stage+'/common');s.mkdir(stage+'/common/utils')
  for local,remote in [('fixture.c','fixture.c'),('oai_fo_phase_continuous.h','common/utils/oai_fo_phase_continuous.h'),('private/functions.inc','functions.inc'),('private/get_sin_cos.c','get_sin_cos.c')]:s.put(str(HERE/local),stage+'/'+remote)
  s.put(str(HERE/'private/preview/openair1/PHY/nr_phy_common/src/nr_phy_common.c'),stage+'/nr_phy_common.c')
 base=receipt['command'];prefix=base[:base.index('cc')+1]
 flags=[x for x in base[base.index('cc')+1:] if x.startswith(('-I','-D','-f','-m','-std'))]
 flags=['-I'+stage]+flags
 builds={};tests=[];commands={}
 for kind in ['normal','sanitized','full_tu']:
  cmd=prefix+(['-O1','-fsanitize=address,undefined','-fno-omit-frame-pointer'] if kind=='sanitized' else ['-O2'])+flags
  if kind=='full_tu':cmd+=['-c',stage+'/nr_phy_common.c','-o',stage+'/nr_phy_common.o']
  else:cmd += ['-Wl,--gc-sections',stage+'/fixture.c',stage+'/get_sin_cos.c','-lm','-o',stage+'/fixture-'+kind]
  commands[kind]=cmd;builds[kind]=run(shlex.join(cmd))
  if kind=='full_tu':continue
  if builds[kind]['exit']!=0:break
  for mode in ['0','1']:
   r=run(shlex.join(['env','OAI_FO_PHASE_CONTINUOUS='+mode,'ASAN_OPTIONS=detect_leaks=0:abort_on_error=1','UBSAN_OPTIONS=halt_on_error=1','nice','-n','15','taskset','-c','2',stage+'/fixture-'+kind]))
   tests.append(dict(kind=kind,mode=mode,**r));assert r['exit']==0,r
 bench=run(shlex.join(['env','OAI_FO_PHASE_CONTINUOUS=1','nice','-n','15','taskset','-c','2',stage+'/fixture-normal','benchmark'])) if builds.get('normal',{}).get('exit')==0 else None
 result={'stage':stage,'builds':builds,'commands':commands,'tests':tests,'benchmark':bench,'RF':False,'ownUE_connected':False,'production_modified':False}
 (HERE/'scratch-test-results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 print(json.dumps(result,indent=2))
finally:c.close()
