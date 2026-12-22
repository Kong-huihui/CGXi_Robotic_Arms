"""Isolated one-TU XER descriptor fix; default inspect, never installs or runs RF."""
from pathlib import Path
import argparse, datetime, hashlib, json, os, shlex, shutil, subprocess, time

R=Path('/home/kong/fix_oran/hardware_migration_20261113')
B=R/'ran/build-dpdkrf'
S=R/'ran/openair2/RRC/NR/MESSAGES/asn1_msg.c'
OLD='8d35db24f609b70c4424bb61bd3bed5ad6e592e8a096785da6ccc4413da99c97'
SRC='26eaf2d19f08b7a5754fb31f6a41a02e8c933d7cc4fbfff32b52262328990823'
NEW='e27c31d9e527f8eb3dfc7be4f8fe60c651e02fe4fabb4847b0694fd77a98b8df'
FROZEN=R/'private/ue-fo-llr-20261116T074934/stage'
OVERRIDES={'CMakeFiles/nr-uesoftmodem.dir/executables/nr-ue.c.o':('nr-ue.c.o','5b2bc88b7b807d01ebfadeae7777a94eea602c3661ef841d87bf1ee50f6c492d'),
 'libPHY_NR_UE.a':('libPHY_NR_UE.a','c87350cb4d3e9c21fe566c850b13a3d44fbc4690777d71fa0798b12acf92cb30'),
 'openair1/PHY/nr_phy_common/libnr_phy_common.a':('libnr_phy_common.a','eb4511b81c358aeb0931fa6c39b9e07d4345a1140570e40a5a6d71c2a2619164')}
def need(ok,why):
 if not ok:raise ValueError(why)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def snap(p):
 st=Path(p).stat();return {'sha256':sha(p),'size':st.st_size,'mode':st.st_mode&0o777,'uid':st.st_uid,'gid':st.st_gid,'mtime_ns':st.st_mtime_ns}
def idle():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   comm=(p/'comm').read_text().strip();args=(p/'cmdline').read_bytes().split(b'\0')
   need(comm not in ('nr-uesoftmodem','nr-softmodem','lte-softmodem','lte-uesoftmodem'),'Active radio '+p.name)
   need(not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in args if x),'Radio supervisor '+p.name)
   if comm in ('ninja','make','cmake','cc1','cc1plus','ld','lto1'):
    cwd=(p/'cwd').resolve();need(cwd!=R/'ran' and R/'ran' not in cwd.parents,'Production build '+p.name)
  except (FileNotFoundError,ProcessLookupError):pass
def run(args,receipt,label,timeout=120):
 argv=list(map(str,args));p=subprocess.run(argv,cwd=B,capture_output=True,text=True,timeout=timeout)
 receipt.setdefault('commands',[]).append({'label':label,'argv':argv,'exit':p.returncode,'stdout':p.stdout[-12000:],'stderr':p.stderr[-12000:]})
 need(p.returncode==0,'Command failed: '+label)
 return p.stdout
def parse_link(line):
 a=shlex.split(line);need(a[:3]==[':','&&','/usr/bin/c++'] and a[-2:]==['&&',':'],'Link envelope')
 a=a[2:-2];need(not set(a)&{'&&',';','|','>','<'},'Shell link operator')
 need(a.count('-o')==1 and a[a.index('-o')+1]=='nr-uesoftmodem','Link target')
 for old in OVERRIDES:need(a.count(old)==1,'Override count '+old)
 need(a.count('libnr_rrc.a')>=1,'RRC archive not linked')
 return a
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--inventory',type=Path,required=True);ap.add_argument('--inventory-sha',required=True);ap.add_argument('--build',action='store_true');a=ap.parse_args()
 need(sha(a.inventory)==a.inventory_sha,'Inventory changed');inv=json.loads(a.inventory.read_text())
 idle();need(sha(B/'nr-uesoftmodem')==OLD and sha(S)==SRC,'Baseline main/source mismatch')
 need(inv['archive']=='libnr_rrc.a' and inv['archive_members']==['asn1_msg.c.o'],'Unexpected RRC archive')
 before=inv['protected'];need(all(snap(p)==v for p,v in before.items()),'Protected input changed since inventory')
 lines=subprocess.check_output(['ninja','-t','commands','nr-uesoftmodem'],cwd=B,text=True).splitlines()
 need(inv['compile_line'] in lines and inv['link_line'] in lines and inv['archive_line'] in lines,'Ninja command changed')
 ca=shlex.split(inv['compile_line']);need(ca[0]=='/usr/bin/cc','Compiler')
 for flag in ('-c','-o','-MF','-MT'):need(ca.count(flag)==1,'Compiler '+flag)
 need(ca[ca.index('-c')+1]==str(S),'Wrong TU')
 la=parse_link(inv['link_line'])
 raw=S.read_bytes();needle=b'xer_fprint(stdout, &asn_DEF_NR_UL_CCCH_Message, (void *)&ul_dcch_msg);'
 need(raw.count(needle)==1,'Logging statement not unique')
 fixed=raw.replace(needle,b'xer_fprint(stdout, &asn_DEF_NR_UL_DCCH_Message, (void *)&ul_dcch_msg);')
 need(hashlib.sha256(fixed).hexdigest()==NEW,'Candidate differs from PHY reviewed one-line fix')
 for name,digest in OVERRIDES.values():need(sha(FROZEN/name)==digest,'Frozen override changed '+name)
 receipt={'status':'inspected_no_changes','RF_started':False,'production_changes':False,'active_main':OLD,'source_before_sha256':SRC,'source_candidate_sha256':NEW,'inventory_sha256':a.inventory_sha,'protected_count':len(before),'protected':before,'baseline_link_expected':OLD,'archive_member':'asn1_msg.c.o'}
 if not a.build:
  print(json.dumps({k:v for k,v in receipt.items() if k!='protected'}));return
 op=R/'private'/('reestab-xer-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S'))
 need(not op.exists(),'Operation exists');op.mkdir(mode=0o700);stage=op/'stage';stage.mkdir(mode=0o700)
 receipt['operation']=str(op);receipt['started_unix']=time.time()
 try:
  idle()
  for name,digest in OVERRIDES.values():shutil.copy2(FROZEN/name,stage/name)
  link=list(la)
  for old,(name,digest) in OVERRIDES.items():link[link.index(old)]=str(stage/name)
  link[link.index('-o')+1]=str(stage/'baseline-nr-uesoftmodem')
  run(['nice','-n','19','taskset','-c','0',*link],receipt,'baseline-link')
  receipt['baseline_link_sha256']=sha(stage/'baseline-nr-uesoftmodem')
  need(receipt['baseline_link_sha256']==OLD,'Baseline link did not exactly reproduce8d35')
  (stage/'asn1_msg.c').write_bytes(fixed)
  obj=stage/'asn1_msg.c.o';compile_argv=list(ca)
  for flag,value in (('-c',stage/'asn1_msg.c'),('-o',obj),('-MF',stage/'asn1_msg.c.o.d'),('-MT',obj)):compile_argv[compile_argv.index(flag)+1]=str(value)
  compile_argv[1:1]=['-iquote',str(S.parent)]
  run(['nice','-n','19','taskset','-c','0',*compile_argv],receipt,'candidate-compile')
  run(['/usr/bin/ar','qc',stage/'libnr_rrc.a',obj],receipt,'candidate-archive')
  run(['/usr/bin/ranlib',stage/'libnr_rrc.a'],receipt,'candidate-ranlib')
  need(subprocess.check_output(['ar','t',str(stage/'libnr_rrc.a')],text=True).splitlines()==['asn1_msg.c.o'],'Archive member list changed')
  candidate_link=[str(stage/'libnr_rrc.a') if x=='libnr_rrc.a' else x for x in link]
  candidate_link[candidate_link.index('-o')+1]=str(stage/'nr-uesoftmodem')
  run(['nice','-n','19','taskset','-c','0',*candidate_link],receipt,'candidate-link')
  receipt['candidate_main_sha256']=sha(stage/'nr-uesoftmodem');need(receipt['candidate_main_sha256']!=OLD,'Candidate unchanged')
  receipt['candidate_object_sha256']=sha(obj);receipt['candidate_archive_sha256']=sha(stage/'libnr_rrc.a')
  check=run(['ldd','-r',stage/'nr-uesoftmodem'],receipt,'candidate-ldd-r')
  need('undefined symbol' not in check and 'not found' not in check,'Unresolved candidate dependency')
  for label,path in [('baseline',stage/'baseline-nr-uesoftmodem'),('candidate',stage/'nr-uesoftmodem')]:
   asm=run(['objdump','-dr','--disassemble=do_RRCReestablishmentComplete',path],receipt,label+'-xer-disassembly')
   (op/(label+'-xer-disassembly.txt')).write_text(asm)
   need('<do_RRCReestablishmentComplete>:' in asm,'Missing function disassembly')
   descriptor='asn_DEF_NR_UL_CCCH_Message' if label=='baseline' else 'asn_DEF_NR_UL_DCCH_Message'
   need(descriptor in asm,'Expected XER descriptor missing from '+label)
  receipt['link_overrides']={str(stage/name):digest for name,digest in OVERRIDES.values()}
  receipt['changed_archive_members']=['asn1_msg.c.o'];receipt['status']='isolated_built_not_installed'
 except BaseException as e:
  receipt['status']='failed_not_installed';receipt['error']=type(e).__name__+': '+str(e);raise
 finally:
  receipt['protected_unchanged']=all(snap(p)==v for p,v in before.items())
  receipt['finished_unix']=time.time();(op/'built-manifest.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
  need(receipt['protected_unchanged'],'Protected inputs changed during isolated build')
 print(json.dumps({k:v for k,v in receipt.items() if k not in ('protected','commands')},ensure_ascii=False))
if __name__=='__main__':main()
