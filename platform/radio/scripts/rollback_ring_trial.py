from remote_ops import run
import shlex
for role,user in [('gnb','yuzhuo'),('ue','kong')]:
 root=f'/home/{user}/fix_oran/hardware_migration_20261113'
 code=f'''from pathlib import Path
import subprocess
r=Path({root!r})
assert not subprocess.run(['pgrep','-x','nr-softmodem'],capture_output=True).stdout
assert not subprocess.run(['pgrep','-x','nr-uesoftmodem'],capture_output=True).stdout
p=r/({'driver-source/OAI_IF/oai_if.c' if role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF/oai_if.c'!r})
assert 'dpdkrf_ring_offset' in p.read_text()
(r/'backup'/{(role+'-oai_if.ring-trial.c')!r}).write_text(p.read_text())
p.write_text((r/'backup'/{(role+'-oai_if.before-ring.c')!r}).read_text())
print('Restored pre-ring-trial driver, retaining signed timing diagnostics')
'''
 rr=run(role,'python3 -c '+shlex.quote(code),20)
 assert rr.get('exit')==0,rr
 print(role,rr['stdout'].strip())
