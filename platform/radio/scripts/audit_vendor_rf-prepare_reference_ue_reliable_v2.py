"""Read-only gNB snapshot + local reliable adapter proposal. No build/deploy/RF."""
from pathlib import Path
import base64,hashlib,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
from patch_ue_control_reliable import adapter

G='/home/yuzhuo/fix_oran/hardware_migration_20261113'
code='''from pathlib import Path
import base64,json
root=Path(ROOT)
snap=root/'reference-current-io/ue-current-v1-source-input'
paths=list(snap.glob('*.h'))+[snap/'dpdkrf_oai.c',root/'reference-ue/common/utils/load_module_shlib.c']
print(json.dumps({str(p.relative_to(root)):base64.b64encode(p.read_bytes()).decode() if p.exists() else None for p in paths}))
'''.replace('ROOT',repr(G))
encoded=base64.b64encode(code.encode()).decode()
r=run('gnb',"python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",20)
assert r['exit']==0,'Read-only original snapshot fetch failed'
payload=json.loads(r['stdout'])
local=Path(__file__).with_name('reference_ue_v2_reliable_proposal')
(local/'source').mkdir(parents=True,exist_ok=True)
old_manifest=json.loads(Path(__file__).with_name('reference_overlay_ue_manifest.json').read_text(encoding='utf-8'))
before={};after={}
for rel,encoded in payload.items():
 assert encoded is not None,rel
 data=base64.b64decode(encoded);name=Path(rel).name
 if name=='load_module_shlib.c':
  (local/name).write_bytes(data)
  loader_flags=[x.strip() for x in data.decode().splitlines() if 'dlopen(' in x or 'RTLD_' in x]
  continue
 before[name]=hashlib.sha256(data).hexdigest()
 assert before[name]==old_manifest['current_source_hashes'][name],('Original v1 snapshot changed',name)
 if name=='dpdkrf_oai.c':data=adapter(data.decode()).encode()
 (local/'source'/name).write_bytes(data);after[name]=hashlib.sha256(data).hexdigest()
assert after['dpdkrf_oai.c']=='2f9d29a3d5e498d73f67b0aa7151c2ea56030b50e713d044a0b7b69e6a3ea817'
report={'status':'local_proposal_only','read_only_remote':'gnb original v1 source snapshot/reference loader; no ownUE connection',
 'source_before':before,'source_after':after,'reference_loader_flags':loader_flags,
 'proposed_source_dir':G+'/reference-current-io/ue-current-v2-reliable-source-input',
 'proposed_build_dir':G+'/reference-current-io/ue-current-v2-reliable',
 'proposed_ue_loader':'/home/kong/fix_oran/hardware_migration_20261113/reference-current-io/ue-current-v2-reliable/loader',
 'build_command':['taskset','-c','2','nice','-n','10','python3',G+'/scripts/build_reference_current_io.py','ue','--current-source-dir',G+'/reference-current-io/ue-current-v2-reliable-source-input','--output',G+'/reference-current-io/ue-current-v2-reliable','--execute'],
 'build_scope':'One adapter translation unit + link + compile-only ABI proof; no PHY/MAC rebuild. Use exact reference headers/flags and original helper with a new output directory. Recheck all protected hashes. -ldl already present in v1 link command.',
 'expected_reference_abi':old_manifest['abi_values'],
 'lower_driver':'Reuse current owned UE libdpdkrf.so SHA60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60, which already exports reliable barrier and pairedlayout; no lower-driver rebuild.',
 'new_public_structs':False,'v1_overlay_preserved':True,
 'execution_authorization':'Not executed. Parent RF-off build/deploy authorization required before staging/building.'}
(local/'proposal.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'status':report['status'],'adapter_sha256':after['dpdkrf_oai.c'],'reference_loader_flags':loader_flags}))
