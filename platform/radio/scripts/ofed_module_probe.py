"""Temporarily compare locally built vendor OFED modules, then restore stock modules."""
from pathlib import Path
import subprocess, os, json, time, hashlib
r=Path(__file__).resolve().parents[1]
assert os.geteuid()==0
def run(*args, check=True):
 p=subprocess.run(args,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
 if check and p.returncode: raise RuntimeError(str(args)+': '+p.stdout)
 return p.stdout.strip()
def loaded(n): return Path('/sys/module',n).exists()
mods=['mlx5_ib','mlx5_core','ib_uverbs','ib_core','mlxfw']
src=r/'build-ofed-kernel/usr/src/mlnx-ofed-kernel-24.10.OFED.24.10.3.2.5.1'
order=['mlx_compat','mlxdevm','mlxfw','ib_core','ib_uverbs','mlx5_core','mlx5_ib']
paths={n:next(src.rglob(n+'.ko')) for n in order}
assert all(loaded(n) for n in mods)
assert not loaded('mlx_compat')
assert 'dev enp4s0' in run('ip','route','get','10.249.26.204')
for dev in ['0000:05:00.0','0000:05:00.1']:
 assert (Path('/sys/bus/pci/devices')/dev/'vendor').read_text().strip()=='0x15b3'
for p in Path('/sys/class/infiniband').iterdir():
 assert any(d in str(p.resolve()) for d in ['0000:05:00.0','0000:05:00.1'])
for p in Path('/proc').glob('[0-9]*'):
 try:
  if (p/'exe').resolve().name in ['nr-softmodem','nr-uesoftmodem','build-driver-probe','build-rf-restart-probe']:
   raise RuntimeError('Active RF process')
  for fd in (p/'fd').iterdir():
   if str(fd.resolve()).startswith('/dev/infiniband/'):
    raise RuntimeError('Active RDMA consumer '+p.name)
 except (FileNotFoundError,PermissionError,ProcessLookupError): pass
for n,p in paths.items():
 assert os.uname().release in run('modinfo','-F','vermagic',str(p))
record={'stock':{n:run('modinfo','-F','filename',n) for n in mods},
 'candidates':{n:{'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'depends':run('modinfo','-F','depends',str(p))} for n,p in paths.items()}}
guard=Path('/run/modprobe.d/oran-migration-ofed-test.conf')
assert not guard.exists()
guard.parent.mkdir(exist_ok=True)
def nic_restore():
 for i in range(40):
  if Path('/sys/class/net/enp5s0f0np0').exists(): break
  time.sleep(.25)
 run('ip','link','set','dev','enp5s0f0np0','mtu','9000')
 run('ethtool','-s','enp5s0f0np0','speed','40000','autoneg','off')
 run('ip','link','set','dev','enp5s0f0np0','up')
 time.sleep(2)
 assert 'dev enp4s0' in run('ip','route','get','10.249.26.204')
try:
 guard.write_text(''.join('blacklist '+n+'\ninstall '+n+' /bin/false\n' for n in order))
 for n in mods: run('rmmod',n)
 for n in order:
  run('insmod',str(paths[n]))
  record.setdefault('loaded_versions',{})[n]={'srcversion':Path('/sys/module',n,'srcversion').read_text().strip(), 'expected':run('modinfo','-F','srcversion',str(paths[n]))}
  assert record['loaded_versions'][n]['srcversion']==record['loaded_versions'][n]['expected']
  print('Loaded',n,flush=True)
 nic_restore()
 record['runtime_version']=Path('/sys/module/mlx5_core/version').read_text().strip()
 record['runtime_modules']='\n'.join(line for line in run('lsmod').splitlines() if line.split()[0] in order)
 env=os.environ.copy()
 env.update(LD_LIBRARY_PATH=str(r/'driver-source/OAI_IF')+':'+str(r/'deps/lib')+':'+str(r/'build-ofed/usr/lib/x86_64-linux-gnu'),
  IBV_DRIVERS_PATH=str(r/'build-ofed/usr/lib/x86_64-linux-gnu/libibverbs'),DPDKRF_PACKET_DIAGNOSTICS='1')
 cmd=[str(r/'build-driver-probe'),'-l','2,4,6','--main-lcore','2','--iova-mode=va','-a','0000:05:00.0',
  '--file-prefix','probe-ofed36','--huge-dir',str(r/'private/huge-1g'),'--socket-mem','2048']
 record['command']=cmd
 with (r/'private/ofed36.log').open('w') as log:
  record['probe_exit']=subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=40).returncode
except Exception as e:
 record['error']=repr(e)
 print('Test error:',repr(e),flush=True)
finally:
 errors=[]
 for n in reversed(order):
  if loaded(n):
   try: run('rmmod',n)
   except Exception as e: errors.append(repr(e))
 guard.unlink(missing_ok=True)
 try:
  run('modprobe','mlx5_core')
  run('modprobe','mlx5_ib')
  nic_restore()
 except Exception as e: errors.append(repr(e))
 record['rollback_errors']=errors
 record['after_version']=Path('/sys/module/mlx5_core/version').read_text().strip() if Path('/sys/module/mlx5_core/version').exists() else 'stock kernel version'
 record['after_route']=run('ip','route','get','10.249.26.204')
 (r/'evidence/ofed36-module-test.json').write_text(json.dumps(record,indent=2)+'\n')
 print(json.dumps(record,indent=2),flush=True)
 if errors: raise RuntimeError('Rollback requires attention')
if 'error' in record: raise RuntimeError(record['error'])
