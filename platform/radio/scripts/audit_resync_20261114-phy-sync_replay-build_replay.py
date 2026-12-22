"""Build/test offline replay on idle supplier host. Never EAL or RF."""
from pathlib import Path
import sys,json,shlex,tarfile,io,hashlib,time
ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT));from remote_ops import connect
c=connect('vendor_gnb')
def run(cmd,timeout=60):
 _,o,e=c.exec_command(cmd,timeout=timeout);out=o.read().decode();err=e.read().decode();code=o.channel.recv_exit_status();return {'exit':code,'stdout':out,'stderr':err}
try:
 r=run('mktemp -d /tmp/oran-sync-replay.XXXXXX');assert r['exit']==0;stage=r['stdout'].strip();assert stage.startswith('/tmp/oran-sync-replay.')
 b=io.BytesIO()
 with tarfile.open(fileobj=b,mode='w:gz') as t:
  for p in (HERE/'private/headers').rglob('*'):
   if p.is_file():t.add(p,arcname='headers/'+p.relative_to(HERE/'private/headers').as_posix())
  for p in (HERE/'private/replay').glob('*.c'):t.add(p,arcname='replay/'+p.name)
 with c.open_sftp() as sf:
  with sf.open(stage+'/input.tar.gz','wb') as f:f.write(b.getvalue())
  sf.put(str(HERE/'private/libdfts-own-9b939095.so'),stage+'/libdfts-own.so')
  sf.put(str(ROOT/'private_snapshots/recent/syncdiag188/ue/rx_sync_iq.c16'),stage+'/rx_sync_iq.c16')
 r=run('tar -xzf '+shlex.quote(stage+'/input.tar.gz')+' -C '+shlex.quote(stage));assert r['exit']==0,r
 original=json.loads((HERE/'private/compile-inventory.json').read_text())['commands'][0];root='/home/yuzhuo/fix_oran/hardware_migration_20261113/ran';tokens=shlex.split(original)
 flags=[s.replace(root,stage+'/headers') for s in tokens if s.startswith(('-D','-I')) and not s.startswith('-DSIMDE_')]
 cmd=['nice','-n','15','taskset','-c','2,3','cc','-O2','-std=gnu11','-march=haswell','-fno-strict-aliasing','-ffunction-sections','-fdata-sections','-Wl,--gc-sections','-Wl,--export-dynamic']+flags+['-I'+stage+'/headers/openair1/PHY/TOOLS']+[stage+'/replay/'+n for n in ['sync_replay.c','cdot_prod.c','dB_routines.c','log2_approx.c']]+['-ldl','-lm','-o',stage+'/sync-replay']
 r=run(shlex.join(cmd),60);out={'stage':stage,'compile':cmd,'result':r,'production_changes':False,'RF_started':False,'EAL_started':False};(HERE/'build-scratch.json').write_text(json.dumps(out,indent=2)+'\n',encoding='utf-8');print(json.dumps(out,indent=2))
finally:c.close()
