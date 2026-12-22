"""Read-only compile-flag and existing executable inventory. No test execution."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import remote_ops
script=r'''import json, pathlib, subprocess
r=pathlib.Path('/home/yuzhuo/fix_oran/hardware_migration_20261113/ran')
b=r/'build-dpdkrf'
names=('nr_rate_matching.c','nr_dlsch_coding.c','ldpc_encoder_optim8segmulti.c','nrLDPC_decoder.c')
if (b/'compile_commands.json').exists():
 cc=json.loads((b/'compile_commands.json').read_text())
 rows=[x for x in cc if pathlib.Path(x['file']).name in names]
else:
 lines=(b/'build.ninja').read_text().splitlines()
 rows=[{'ninja_line':i+1,'text':'\n'.join(lines[i:i+8])} for i,line in enumerate(lines) if line.startswith('build ') and any('/'+n+'.o:' in line for n in names)]
existing=[{'name':p.name,'bytes':p.stat().st_size} for p in b.iterdir() if p.is_file() and any(t in p.name.lower() for t in ['ldpc','dlsim','ulsim','test'])]
print(json.dumps({'compile_entries':rows,'existing':existing},indent=2))
'''
r=remote_ops.run('gnb',"python3 - <<'PY'\n"+script+"\nPY",30)
p=Path(__file__).resolve().parent/'coding_boundary_audit'/'own-build-inspection.json'
p.write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8')
if r.get('exit')==0:
    d=json.loads(r['stdout'])
    print(json.dumps({'existing':d['existing'],'compile_entries':len(d['compile_entries']),
                     'USE128BIT_in_commands':any('USE128BIT' in str(x) for x in d['compile_entries'])},indent=2))
else:
    print(json.dumps({k:v for k,v in r.items() if k!='stdout'}))
