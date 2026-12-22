"""Offline guard tests using exact command forms; no SSH or filesystem mutation."""
import ast,json,re,shlex
from pathlib import Path
here=Path(__file__).resolve().parent
tree=ast.parse((here/'deploy_remote.py').read_text())
names={'plan_commands','allowed_checks','verify_no_pending_compilation'}
selected=ast.Module(body=[x for x in tree.body if isinstance(x,ast.FunctionDef)and x.name in names],type_ignores=[])
env={'re':re,'shlex':shlex,'build':Path('/home/kong/fix_oran/hardware_migration_20261113/ran/build-dpdkrf'),'ran':Path('/home/kong/fix_oran/hardware_migration_20261113/ran')}
exec(compile(selected,'extracted_deploy_guards','exec'),env)
allow=env['allowed_checks']();verify=env['verify_no_pending_compilation']
text='\n'.join(f'[{i+1}/3] '+shlex.join(cmd)for i,cmd in enumerate(allow))
assert verify(text)==allow
assert verify('ninja: no work to do.\n')==[]
rejected=0
for bad in (text+'\n[4/4] /usr/bin/gcc -c unrelated.c',text+'\n[4/4] '+shlex.join(allow[0]),'unexpected output'):
 try:verify(bad)
 except AssertionError:rejected+=1
assert rejected==3
source=(here/'deploy_remote.py').read_text()
rollback=next(x for x in tree.body if isinstance(x,ast.FunctionDef)and x.name=='rollback')
body=ast.get_source_segment(source,rollback)
assert body.index('os.utime(source,None)')<body.index("bounded_build('rollback_original_source')")<body.index("restore_meta(source,state['source_before'],times=True)")
report={'passed':True,'exact_always_run_argv_allowlist':True,'unknown_compile_rejected':True,'duplicate_rejected':True,'unrecognized_plan_rejected':True,'rollback_forces_original_object_rebuild_before_restoring_mtime':True,'no_remote_operations':True}
(here/'deployment-guard-tests.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report))
