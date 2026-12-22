"""Read-only remote inventory for the RRC XER descriptor correction. No builds."""
from pathlib import Path
import hashlib,json,os,shlex,subprocess
R=Path('/home/kong/fix_oran/hardware_migration_20261113')
B=R/'ran/build-dpdkrf'
SRC=R/'ran/openair2/RRC/NR/MESSAGES/asn1_msg.c'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def snap(p):
 s=Path(p).stat();return {'sha256':sha(p),'size':s.st_size,'mode':s.st_mode&0o777,'uid':s.st_uid,'gid':s.st_gid,'mtime_ns':s.st_mtime_ns}
active=[]
for p in Path('/proc').glob('[0-9]*'):
 try:
  comm=(p/'comm').read_text().strip();argv=(p/'cmdline').read_bytes().split(b'\0')
  if comm in ('nr-uesoftmodem','nr-softmodem','lte-softmodem','lte-uesoftmodem') or any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in argv if x):active.append({'pid':int(p.name),'comm':comm,'exe':str((p/'exe').resolve()),'cwd':str((p/'cwd').resolve())})
 except (FileNotFoundError,ProcessLookupError):pass
assert not active,active
main=snap(B/'nr-uesoftmodem')
assert main['sha256']=='8d35db24f609b70c4424bb61bd3bed5ad6e592e8a096785da6ccc4413da99c97',main
lines=subprocess.check_output(['ninja','-t','commands','nr-uesoftmodem'],cwd=B,text=True).splitlines()
compile_lines=[l for l in lines if str(SRC) in l and ' -c ' in l]
assert len(compile_lines)==1,len(compile_lines)
cargs=shlex.split(compile_lines[0]);obj=cargs[cargs.index('-o')+1]
archives=[l for l in lines if obj in l and '/usr/bin/ar ' in l]
assert len(archives)==1,len(archives)
aa=shlex.split(archives[0]);ai=aa.index('/usr/bin/ar');arc=aa[ai+2]
link=[l for l in lines if ' -o nr-uesoftmodem ' in l];assert len(link)==1,len(link)
la=shlex.split(link[0]);link_inputs=[]
for x in la:
 if x.endswith(('.a','.o','.so')) and (B/x).is_file():link_inputs.append(str((B/x).resolve()))
special=[SRC,B/obj,B/arc,B/'nr-uesoftmodem',B/'CMakeCache.txt',B/'build.ninja',B/'.ninja_log',B/'.ninja_deps']
stage=R/'private/ue-fo-llr-20261116T074934/stage'
special += [stage/x for x in ('nr-ue.c.o','libPHY_NR_UE.a','libnr_phy_common.a','nr-uesoftmodem')]
bindings={}
for p in sorted((R/'configs').glob('*registry.json')):
 if p.name in ('ue-sync-iq-gain2-registry.json','ue-prach-linear-amp-registry.json','ue-fo-phase-continuous-registry.json','private-llr-registry.json'):bindings[str(p.relative_to(R))]=p.read_text()
for name in ('ue_prach_linear_amp.py','ue_fo_phase_continuous.py','private_llr_runtime.py'):
 p=R/'scripts'/name
 if p.exists():bindings[str(p.relative_to(R))]=p.read_text()
special += [R/k for k in bindings]
dependencies=subprocess.check_output(['ninja','-t','deps',obj],cwd=B,text=True)
deps=[Path(x.strip()) for x in dependencies.splitlines()[1:] if x.startswith('    ') and x.strip()]
assert len(deps)>20,len(deps)
special += [p if p.is_absolute() else B/p for p in deps]
for rel in ('ran/build-dpdkrf/libldpc.so','ran/build-dpdkrf/libdfts.so','ran/build-dpdkrf/liboai_dpdkrfdevif.so','driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'):
 special.append(R/rel)
protected={str(p):snap(p) for p in sorted(set(special+[Path(p) for p in link_inputs]))}
print(json.dumps({'status':'read_only_inventory','RF_off':True,'active_radios':active,'main':main,'source':snap(SRC),'source_text':SRC.read_text(),'compile_line':compile_lines[0],'object':obj,'archive_line':archives[0],'archive':arc,'archive_members':subprocess.check_output(['ar','t',str(B/arc)],text=True).splitlines(),'link_line':link[0],'bindings':bindings,'protected':protected,'dependencies':dependencies},ensure_ascii=False))
