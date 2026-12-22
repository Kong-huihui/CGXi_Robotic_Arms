"""Compile only a /tmp copy with exact own-UE target flags. No deploy/RF."""
from pathlib import Path
import sys,json,shlex,time,base64
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
base=Path(__file__).resolve().parents[1];root='/home/kong/fix_oran/hardware_migration_20261113'
directory='/tmp/oran-ue-control-adapter-'+str(time.time_ns())
c=connect('ue');s=c.open_sftp();s.mkdir(directory)
source=base/'audit_vendor_rf/ue_control_fixture/ue_control_preview/ran/radio/DPDKRF/dpdkrf_oai.c'
with s.open(directory+'/dpdkrf_oai.c','wb') as f:f.write(source.read_bytes())
loader=s.open(root+'/ran/common/utils/load_module_shlib.c').read().decode(errors='replace')
s.close()
script=r'''
import subprocess,shlex,pathlib,json,hashlib
root=ROOT;directory=DIRECTORY;build=root+'/ran/build-dpdkrf'
protected=[root+'/ran/radio/DPDKRF/dpdkrf_oai.c',build+'/liboai_dpdkrfdevif.so',build+'/nr-uesoftmodem']
before={p:hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for p in protected}
cmds=subprocess.check_output(['ninja','-C',build,'-t','commands','oai_dpdkrfdevif'],text=True)
lines=[l for l in cmds.splitlines() if ' -c ' in l and '/radio/DPDKRF/dpdkrf_oai.c' in l]
assert len(lines)==1
cmd=shlex.split(lines[0]);
if pathlib.Path(cmd[0]).name=='ccache':cmd=cmd[1:]
for option,value in [('-o',directory+'/adapter.o'),('-MF',directory+'/adapter.d'),('-MT',directory+'/adapter.o'),('-c',directory+'/dpdkrf_oai.c')]:
 assert cmd.count(option)==1
 cmd[cmd.index(option)+1]=value
cmd+=['-I'+root+'/ran/radio/DPDKRF','-march=haswell','-mno-avx512f']
p=subprocess.run(['taskset','-c','2','nice','-n','10']+cmd,cwd=build,capture_output=True,text=True)
after={p:hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for p in protected}
print(json.dumps({'directory':directory,'exit':p.returncode,'stderr':p.stderr,'stdout':p.stdout,'protected_before':before,'protected_after':after,'protected_unchanged':before==after,'command':cmd}))
'''.replace('ROOT',repr(root)).replace('DIRECTORY',repr(directory))
encoded=base64.b64encode(script.encode()).decode()
_,stdout,stderr=c.exec_command("python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=45)
out=stdout.read().decode();err=stderr.read().decode();code=stdout.channel.recv_exit_status();c.close()
assert code==0,(code,err)
d=json.loads(out);d['loader_dlopen_lines']=[line for line in loader.splitlines() if 'RTLD_' in line]
(base/'audit_vendor_rf/ue_control_adapter_compile.json').write_text(json.dumps(d,indent=2))
print(json.dumps({k:v for k,v in d.items() if k not in ['command','protected_before','protected_after']},indent=2))
raise SystemExit(d['exit'])
