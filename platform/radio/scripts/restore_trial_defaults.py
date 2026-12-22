"""Return unsuccessful amplitude/driver optimization trials to pre-trial defaults."""
from remote_ops import run
import shlex
for role,user in [('gnb','yuzhuo'),('ue','kong')]:
 root=f'/home/{user}/fix_oran/hardware_migration_20261113'
 code=f'''from pathlib import Path
import subprocess
r=Path({root!r})
assert not subprocess.run(['pgrep','-x','nr-softmodem'],capture_output=True).stdout
assert not subprocess.run(['pgrep','-x','nr-uesoftmodem'],capture_output=True).stdout
d=r/({'driver-source/OAI_IF' if role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF'!r})
p=d/'Makefile';s=p.read_text()
assert 'CFLAGS_app += -march=haswell -O3' in s
p.write_text(s.replace('CFLAGS_app += -march=haswell -O3','CFLAGS_app += -march=haswell'))
if {role!r}=='ue':
 p=r/'ran/openair1/PHY/impl_defs_top.h'
 assert '#define AMP_SHIFT 11' in p.read_text()
 p.write_text((r/'backup/impl_defs_top.before-vendor-amp11.h').read_text())
print('Restored driver O2 and own UE AMP9; supplier reference retains binary-verified AMP11')
'''
 rr=run(role,'python3 -c '+shlex.quote(code),20)
 assert rr.get('exit')==0,rr
 print(role,rr['stdout'].strip())
