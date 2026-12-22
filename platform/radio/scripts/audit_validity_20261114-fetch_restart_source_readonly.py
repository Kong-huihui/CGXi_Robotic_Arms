"""Vendor/owned code evidence only; never initializes hardware."""
import json,sys,shlex,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from remote_ops import run
SCRIPT=r'''
import hashlib,json,subprocess,shutil,os
from pathlib import Path
root=Path(ROOTVAL)
if shutil.which('rg'):
 inventory=subprocess.run(['rg','--files',str(root)],capture_output=True,text=True,timeout=20)
 names=inventory.stdout.splitlines()
else:
 names=[]
 for parent,dirs,files in os.walk(root):
  dirs[:]=[d for d in dirs if d not in ('.git','.cache','node_modules','.local')]
  for n in files:
   if n in ('uiPlot.c','dpdkrf.c','main.c','dpdkrf_lib.h','drv_if.c'):names.append(str(Path(parent)/n))
paths=[Path(s) for s in names if Path(s).name in ('uiPlot.c','dpdkrf.c','main.c','dpdkrf_lib.h','drv_if.c') and ('dpdkrf' in s.lower() or 'linux_drv' in s)]
out=[]
for p in paths:
 if not p.is_file() or p.stat().st_size>500000:continue
 text=p.read_text(errors='replace')
 if any(s in text for s in ['rebootHw','debugMode','69542918','setCtrlMsg']):
  out.append({'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'text':text})
print(json.dumps(out))
'''
if __name__=='__main__':
    receipt=[]
    for role,base in [('ue','/home/kong/fix_oran/hardware_migration_20261113/driver-source/dpdkrf_v4/linux_drv'),('vendor_ue','/home/oi')]:
        r=run(role,'python3 -c '+shlex.quote(SCRIPT.replace('ROOTVAL',repr(base))),45)
        assert r.get('exit')==0,{k:r.get(k) for k in ('exit','error','stderr')}
        items=json.loads(r['stdout']);dest=ROOT/'private_snapshots/restart_source'/role;dest.mkdir(parents=True,exist_ok=True)
        for i,item in enumerate(items):(dest/f'{i}-{Path(item["path"]).name}').write_text(item['text'],encoding='utf-8')
        (dest/'raw-source-receipt.json').write_text(json.dumps(items),encoding='utf-8')
        receipt.append({'role':role,'files':[{'path':v['path'],'sha256':v['sha256'],'cache':str((dest/f'{i}-{Path(v["path"]).name}').relative_to(ROOT))} for i,v in enumerate(items)]})
    (Path(__file__).parent/'restart-source-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(receipt))
