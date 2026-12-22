"""Release only the temporary EAL probe's persistent hugepage files."""
import sys,os
from pathlib import Path
role=sys.argv[1]
assert os.geteuid()==0 and role in ('gnb','ue','ctrl')
prefix='/dev/hugepages/probe-'+role
for proc in Path('/proc').glob('[0-9]*'):
 try:
  if prefix in (proc/'maps').read_text():
   raise RuntimeError('Probe hugepages still mapped by process '+proc.name)
 except (FileNotFoundError,ProcessLookupError,PermissionError): pass
paths=list(Path('/dev/hugepages').glob('probe-'+role+'*'))
for p in paths:
 assert p.parent==Path('/dev/hugepages') and p.name.startswith('probe-'+role)
 if p.is_file(): p.unlink()
print('Removed inactive probe page files:',len(paths))
