"""RF-off baseline reproducibility/ABI probe. Independent scratch, never install.

Root authorization required to execute. The reviewed deployment helper supplies
strict original source/main/dependency/cache guards. This script only builds
staged objects/executables and records comparison evidence.
"""
from pathlib import Path
import datetime,hashlib,importlib.util,json,os,shlex,struct,subprocess,time

HELPER=Path('/home/kong/fix_oran/hardware_migration_20261113/control/resync_assets_1794642753414168800/stage_resync_candidate.py')
HELPER_SHA='720e002c00c995d4102a04ea8f58e83bab407efcb59e7a9856f57b5b5b429f7a'
assert hashlib.sha256(HELPER.read_bytes()).hexdigest()==HELPER_SHA
spec=importlib.util.spec_from_file_location('resync_guard',HELPER);guard=importlib.util.module_from_spec(spec);spec.loader.exec_module(guard)

def sections(path):
 raw=Path(path).read_bytes();assert raw[:6]==b'\x7fELF\x02\x01'
 shoff=struct.unpack_from('<Q',raw,40)[0];entsize,count,stridx=struct.unpack_from('<HHH',raw,58)
 rows=[struct.unpack_from('<IIQQQQIIQQ',raw,shoff+i*entsize) for i in range(count)]
 strings=raw[rows[stridx][4]:rows[stridx][4]+rows[stridx][5]]
 result=[]
 for row in rows:
  name=strings[row[0]:].split(b'\0',1)[0].decode()
  data=raw[row[4]:row[4]+row[5]] if row[1]!=8 else b''
  result.append({'name':name,'type':row[1],'flags':row[2],'address':row[3],'size':row[5],
   'link':row[6],'entsize':row[9],'data':data,'sha256':hashlib.sha256(data).hexdigest()})
 return result
def summarize_elf(path):
 return {'sha256':guard.sha(path),'bytes':Path(path).stat().st_size,
  'sections':{x['name']:{k:x[k] for k in ('type','flags','size','sha256')} for x in sections(path)},
  'compiler_comment':guard.capture(['readelf','-p','.comment',str(path)])}
def function_sizes(path):
 result={}
 for line in guard.capture(['nm','--defined-only','--print-size','--format=posix',str(path)]).splitlines():
  parts=line.split()
  if len(parts)==4 and parts[1] in ('t','T','w','W'):result[parts[0]]=int(parts[3],16)
 return result
def differences(a,b):
 return [{'symbol':n,'original_bytes':a.get(n),'rebuilt_bytes':b.get(n)} for n in sorted(a.keys()|b.keys()) if a.get(n)!=b.get(n)]
def array_values(path,name):
 sec=sections(path);sym=next(x for x in sec if x['type']==2);names=sec[sym['link']]['data']
 for off in range(0,len(sym['data']),sym['entsize']):
  index,info,other,shndx,value,size=struct.unpack_from('<IBBHQQ',sym['data'],off)
  sname=names[index:].split(b'\0',1)[0].decode()
  if sname==name:
   assert size%8==0
   data=sec[shndx]['data'][value:value+size]
   return list(struct.unpack('<'+'Q'*(size//8),data))
 raise AssertionError('layout_symbol_missing')
def run(argv,label,operation):
 guard.idle()
 with (operation/(label+'.log')).open('w') as log:
  p=subprocess.run(['taskset','-c','0,6','nice','-n','19','timeout','--kill-after=5','180',*argv],
   cwd=guard.BUILD,stdout=log,stderr=subprocess.STDOUT,timeout=195)
 assert p.returncode==0,(label,p.returncode)
 return {'argv':argv,'exit':p.returncode,'log_bytes':(operation/(label+'.log')).stat().st_size}

state=guard.inspect();guard.idle()
scratch=guard.ROOT/'audit-scratch';scratch.mkdir(exist_ok=True)
operation=scratch/('ue-baseline-rebuild-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S'))
operation.mkdir(exist_ok=False);stage=operation/'stage';stage.mkdir()
source=guard.SOURCE.read_bytes();assert hashlib.sha256(source).hexdigest()==guard.OLD_SOURCE
(stage/'nr-ue.c').write_bytes(source)
(stage/'original-cache-nr-ue.c.o').write_bytes((guard.BUILD/guard.OBJECT).read_bytes())
ca,la=guard.commands_for_stage(state['compile_command'],state['link_command'],stage)
report={'operation':str(operation),'status':'prepared','production_mutated':False,'RF_started':False,
        'expected_source':guard.OLD_SOURCE,'expected_main':guard.OLD_EXE,'guard_helper_sha256':HELPER_SHA,
        'protected_count':len(state['protected']),'source_count':len(state['source_hashes']),
        'compiler_flags_unchanged':True,'full_ninja_executed':False}
def save():guard.save(operation/'result.json',report)
save()
try:
 report['compile']=run(ca,'baseline-compile',operation);guard.assert_protected(state)
 report['link']=run(la,'baseline-link',operation);guard.assert_protected(state)
 old=stage/'original-cache-nr-ue.c.o';new=stage/'nr-ue.c.o'
 report['original_object']=summarize_elf(old);report['rebuilt_object']=summarize_elf(new)
 report['original_main']=summarize_elf(guard.EXE);report['rebuilt_main']=summarize_elf(stage/'nr-uesoftmodem')
 report['function_size_differences']=differences(function_sizes(old),function_sizes(new))
 a=report['original_object']['sections'];b=report['rebuilt_object']['sections']
 report['changed_object_sections']=[n for n in sorted(a.keys()|b.keys()) if a.get(n)!=b.get(n)]
 report['object_text_identical']=a.get('.text')==b.get('.text')
 # Record target built-ins and OAI configuration macros using the exact flag
 # vector. This has no compiler object/cache output and no production writes.
 macros=shlex.split(state['compile_command'])
 for flag in ('-c','-o','-MF','-MT'):
  i=macros.index(flag);del macros[i:i+2]
 macros.remove('-MD');macros+=['-dM','-E',str(stage/'nr-ue.c')]
 macrotext=guard.capture(['taskset','-c','0,6','nice','-n','19',*macros])
 prefixes=('NR_UE_CAPABILITY_SLOT_RX_TO_TX','AVX','__AVX','__SSE','SIMDE_','__GFNI','GFNI','CMAKE_BUILD_TYPE','T_TRACER','MAX_NUM_CCs')
 report['current_macro_subset']={line.split()[1]:' '.join(line.split()[2:]) for line in macrotext.splitlines()
                                if line.startswith('#define ') and line.split()[1].startswith(prefixes)}
 layout_fields=[('sizeof_PHY_VARS_NR_UE','sizeof(PHY_VARS_NR_UE)'),
  *[(name,'offsetof(PHY_VARS_NR_UE,'+name+')') for name in ('frame_parms','nrUE_config','received_config_request','synch_request','is_synchronized','initial_fo','dl_Doppler_shift','dl_actors','ul_actors','process_slot_tx_barriers')],
  ('sizeof_NR_DL_FRAME_PARMS','sizeof(NR_DL_FRAME_PARMS)'),
  *[('frame_'+name,'offsetof(NR_DL_FRAME_PARMS,'+name+')') for name in ('dl_CarrierFreq','ul_CarrierFreq','ssb_start_subcarrier')],
  ('sizeof_fapi_nr_config_request_t','sizeof(fapi_nr_config_request_t)'),
  ('pipeline_slots','NR_UE_CAPABILITY_SLOT_RX_TO_TX')]
 header=source.decode().split('/*\n *  NR SLOT PROCESSING SEQUENCE',1)[0]
 layout=header+'\n#include <stddef.h>\nconst uint64_t resync_layout_values[] = {\n'+',\n'.join(x[1] for x in layout_fields)+'\n};\n'
 (stage/'layout-probe.c').write_text(layout)
 layout_args=list(ca)
 for flag,value in [('-c',stage/'layout-probe.c'),('-o',stage/'layout-probe.o'),('-MF',stage/'layout-probe.o.d'),('-MT',stage/'layout-probe.o')]:layout_args[layout_args.index(flag)+1]=str(value)
 report['layout_compile']=run(layout_args,'layout-compile',operation)
 report['current_header_layout']=dict(zip((x[0] for x in layout_fields),array_values(stage/'layout-probe.o','resync_layout_values')))
 for label,path in [('original',old),('rebuilt',new)]:
  assembly=guard.capture(['objdump','-dr','-Mintel',str(path)])
  (operation/(label+'-nrue.asm')).write_text(assembly)
 # The original object has no debug information in a Release build. Structure
 # offsets above describe current headers; comparison of machine-code access
 # offsets, not these values alone, is required to infer original object ABI.
 report['layout_scope']='Current-header layout only; original Release object ABI must be inferred from disassembly and field accesses, not assumed identical.'
 guard.assert_protected(state);guard.idle();assert guard.sha(guard.SOURCE)==guard.OLD_SOURCE and guard.sha(guard.EXE)==guard.OLD_EXE
 report.update(status='complete_not_installed',protected_inputs_unchanged=True,original_main_unchanged=True)
 save();print(json.dumps(report,indent=2))
except BaseException as exc:
 report.update(status='failed_production_unchanged',error=repr(exc));save();raise
