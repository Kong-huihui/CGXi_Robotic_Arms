"""Read actual own-gNB Ninja commands; no staging, mutation, compilation or RF."""
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect

code=r'''
import hashlib,json,pathlib,subprocess,time
r=pathlib.Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
b=r/'ran/build-dpdkrf'
targets=['openair2/LAYER2/nr_rlc/CMakeFiles/nr_rlc_core.dir/nr_rlc_entity_am.c.o','openair2/LAYER2/nr_rlc/libnr_rlc.a','nr-softmodem']
out={'read_only':True,'unix':time.time(),'commands':[]}
for t in targets:
 c=subprocess.check_output(['ninja','-t','commands',t],cwd=b,text=True).splitlines()[-1]
 out['commands'].append({'target':t,'command':c,'command_sha256':hashlib.sha256(c.encode()).hexdigest(),'current_target_sha256':hashlib.sha256((b/t).read_bytes()).hexdigest()})
out['ninja_dry_run']=subprocess.check_output(['ninja','-n','nr-softmodem'],cwd=b,text=True)
print(json.dumps(out))
'''
client=connect('gnb')
try:
    _,out,err=client.exec_command("python3 - <<'PY'\n"+code+"\nPY",timeout=60)
    raw,errors=out.read().decode(),err.read().decode()
    if out.channel.recv_exit_status(): raise RuntimeError(errors)
    result=json.loads(raw)
    path=Path(__file__).parent/'actual-ninja-three-command-plan.json'
    path.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'saved':str(path),'commands':[{k:v for k,v in c.items() if k!='command'} for c in result['commands']],'dry_run':result['ninja_dry_run']}))
finally: client.close()
