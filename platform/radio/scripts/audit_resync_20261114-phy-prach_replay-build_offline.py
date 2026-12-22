"""Build and run standalone offline templates on idle vendor, never RF/EAL."""
import hashlib,io,json,shlex,sys,tarfile
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
SYNC=HERE.parent/'sync_replay'
old_stage=json.loads((SYNC/'build-scratch.json').read_text(encoding='utf-8'))['stage']
c=connect('vendor_gnb')
def run(cmd,timeout=60):
 _,o,e=c.exec_command(cmd,timeout=timeout);out=o.read().decode();err=e.read().decode();rc=o.channel.recv_exit_status();return {'exit':rc,'stdout':out,'stderr':err}
try:
 r=run('mktemp -d /tmp/oran-prach-offline.XXXXXX');assert r['exit']==0;stage=r['stdout'].strip();assert stage.startswith('/tmp/oran-prach-offline.')
 with c.open_sftp() as sf:
  for p in (HERE/'private/replay').glob('*.c'):sf.put(str(p),stage+'/'+p.name)
  sf.mkdir(stage+'/PHY');sf.mkdir(stage+'/PHY/NR_TRANSPORT');sf.put(str(HERE/'private/extra_headers/openair1/PHY/NR_TRANSPORT/nr_prach.h'),stage+'/PHY/NR_TRANSPORT/nr_prach.h')
 original=json.loads((SYNC/'private/compile-inventory.json').read_text(encoding='utf-8'))['commands'][0]
 ran='/home/yuzhuo/fix_oran/hardware_migration_20261113/ran'
 flags=[x.replace(ran,old_stage+'/headers') for x in shlex.split(original) if x.startswith(('-D','-I')) and not x.startswith('-DSIMDE_')]
 cmd=['nice','-n','15','taskset','-c','2,3','cc','-O2','-std=gnu11','-march=haswell','-fno-strict-aliasing','-ffunction-sections','-fdata-sections','-Wl,--gc-sections','-Wl,--export-dynamic','-I'+stage]+flags+['-I'+old_stage+'/headers/openair1/PHY/TOOLS',stage+'/prach_generator.c',stage+'/signal_energy.c','-ldl','-lm','-o',stage+'/prach-generator']
 r=run(shlex.join(cmd));proof={'stage':stage,'headers_stage':old_stage,'command':cmd,'compile':r,'RF':False,'EAL':False,'production_changes':False}
 (HERE/'build-receipt.json').write_text(json.dumps(proof,indent=2)+'\n',encoding='utf-8')
 if r['exit']!=0:print(json.dumps(proof,indent=2));sys.exit(1)
 runs={}
 for amp in [2048,0,-32]:
  target=stage+'/amp'+str(amp);r=run('mkdir '+shlex.quote(target));assert r['exit']==0
  cmd=['nice','-n','15','taskset','-c','2,3',stage+'/prach-generator',old_stage+'/libdfts-own.so',target,str(amp),'273']
  r=run(shlex.join(cmd));runs[str(amp)]={k:v for k,v in r.items() if k!='stdout'}
  assert r['exit']==0,r
  meta=[json.loads(x) for x in r['stdout'].splitlines() if x.startswith('{')];assert len(meta)==64
  local=HERE/'private/templates'/('amp'+str(amp));local.mkdir(parents=True,exist_ok=True)
  with c.open_sftp() as sf:
   for item in meta:
    name='preamble-%02d.iq16'%item['preamble'];sf.get(target+'/'+name,str(local/name));item['sha256']=hashlib.sha256((local/name).read_bytes()).hexdigest()
  (local/'manifest.json').write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8')
  runs[str(amp)]['template_count']=len(meta);runs[str(amp)]['all_nonzero']=all(x['nonzero_components']>0 for x in meta);runs[str(amp)]['max_peak']=max(x['peak'] for x in meta)
 proof['runs']=runs
 r=run('sha256sum '+shlex.quote(stage+'/prach-generator')+' '+shlex.quote(old_stage+'/libdfts-own.so'));proof['binary_hashes']=r['stdout']
 (HERE/'build-receipt.json').write_text(json.dumps(proof,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({'stage':stage,'compile_exit':proof['compile']['exit'],'runs':runs,'binary_hashes':proof['binary_hashes']},indent=2))
finally:c.close()
