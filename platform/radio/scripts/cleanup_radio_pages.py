"""Release only unreferenced hugepage files owned by a stopped migration role."""
from pathlib import Path
import os,sys
role=sys.argv[1]
assert os.geteuid()==0 and role in ('gnb','ue')
prefix='own-'+role+'map_'
for proc in Path('/proc').glob('[0-9]*'):
 try:
  if '/dev/hugepages/'+prefix in (proc/'maps').read_text():
   raise RuntimeError('Radio pages still mapped by PID '+proc.name)
 except (FileNotFoundError,ProcessLookupError,PermissionError): pass
pages=[p for p in Path('/dev/hugepages').glob(prefix+'*') if p.name[len(prefix):].isdigit()]
for p in pages:
 assert p.is_file() and not p.is_symlink() and p.parent==Path('/dev/hugepages')
 p.unlink()
print('Released unused migration hugepage files:',len(pages))
