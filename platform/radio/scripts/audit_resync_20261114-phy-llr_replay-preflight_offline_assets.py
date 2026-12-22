"""Read-only supplier scratch inventory. Never connects an owned radio host."""
from pathlib import Path
import hashlib,json,shlex,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
registry=json.loads((HERE/'offline-registry.json').read_text())
scratch=json.loads((HERE/'scratch-build.json').read_text())['scratch']
code=r'''
import hashlib,json,pathlib
root=pathlib.Path(SCRATCH);registry=REGISTRY;out={'scratch':str(root),'role':'vendor_gnb','read_only':True,'RF':False,'adapters':{}}
flags=set(pathlib.Path('/proc/cpuinfo').read_text().split('flags',1)[-1].splitlines()[0].split())
for role,expected in registry['adapters'].items():
 adapter=root/('adapter-'+role);libs=list((root/(role+'_snapshot/ran')).rglob('libldpc.so'))
 entry={'adapter_path':str(adapter),'library_candidates':[str(x) for x in libs]}
 if adapter.is_file() and len(libs)==1:
  library=libs[0];entry.update(adapter_sha256=hashlib.sha256(adapter.read_bytes()).hexdigest(),library_path=str(library),library_sha256=hashlib.sha256(library.read_bytes()).hexdigest(),missing_CPU_flags=sorted(set(expected['required_cpu_flags'])-flags))
  entry['passed']=entry['adapter_sha256']==expected['adapter_sha256'] and entry['library_sha256']==expected['library_sha256'] and not entry['missing_CPU_flags']
 else:entry['passed']=False
 out['adapters'][role]=entry
out['all_passed']=all(x['passed'] for x in out['adapters'].values())
print(json.dumps(out))
'''.replace('SCRATCH',repr(scratch)).replace('REGISTRY',repr(registry))
c=connect('vendor_gnb')
try:
 _,o,e=c.exec_command(shlex.join(['python3','-c',code]),timeout=45)
 stdout=o.read().decode();stderr=e.read().decode();rc=o.channel.recv_exit_status();assert rc==0,(rc,stderr)
 result=json.loads(stdout);result['registry_sha256']=hashlib.sha256((HERE/'offline-registry.json').read_bytes()).hexdigest()
 (HERE/'offline-preflight-20261116.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 print(json.dumps(result,indent=2))
finally:c.close()
