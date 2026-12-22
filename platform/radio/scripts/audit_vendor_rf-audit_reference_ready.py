"""Read-only bounded reference source/ELF audit. No builds, radio calls, or writes remotely."""
from pathlib import Path
import argparse,base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
p=argparse.ArgumentParser();p.add_argument('role',choices=['gnb','ue']);a=p.parse_args()
script=r'''
import hashlib,json,pathlib,re,subprocess
root=pathlib.Path(ROOT)
source_names=['radio/DPDKRF/dpdkrf_oai.c','radio/DPDKRF/dpdkrf_timestamp.h','radio/DPDKRF/CMakeLists.txt','radio/COMMON/common_lib.h','openair1/PHY/impl_defs_top.h','openair1/PHY/TOOLS/defs.h','openair2/GNB_APP/gnb_paramdef.h','openair2/LAYER2/nr_pdcp/nr_pdcp_oai_api.c','openair2/LAYER2/nr_rlc/nr_rlc_oai_api.c','executables/nr-ue.c','CMakeLists.txt']
out={'role':ROLE,'sources':{},'binaries':{},'manifests':{},'build_settings':{}}
repos=['ran','reference-gnb','reference-ue'] if ROLE=='gnb' else ['ran']
for repo in repos:
 d=root/repo
 if not d.exists():continue
 for rel in source_names:
  f=d/rel
  if not f.exists():continue
  data=f.read_bytes();text=data.decode(errors='replace')
  result={'sha256':hashlib.sha256(data).hexdigest(),'mtime_ns':f.stat().st_mtime_ns,'lines':[str(i)+':'+line for i,line in enumerate(text.splitlines(),1) if any(x in line for x in ['AMP_SHIFT','DPDKRF_RX_SHIFT','DPDKRF_RX_AFTER_TUNE_SHIFT','dpdkrf_rx_timestamp','dpdkrf_tx_timestamp','radio_epoch','RX_TO_TX_SLOTS','force_256qam_off','RLC queue','PDCP data ind','UEthread_','march=','AVX512'])]}
  if rel in ['radio/DPDKRF/dpdkrf_oai.c','radio/DPDKRF/dpdkrf_timestamp.h','radio/DPDKRF/CMakeLists.txt','radio/COMMON/common_lib.h']:
   result['content']=text
  out['sources'][repo+'/'+rel]=result
 build=d/('build-dpdkrf' if repo=='ran' else 'build-reference')
 cache=build/'CMakeCache.txt'
 if cache.exists():out['build_settings'][str(build)]=[line for line in cache.read_text().splitlines() if line.startswith(('AVX','CMAKE_C_FLAGS:','CMAKE_CXX_FLAGS:','CMAKE_BUILD_TYPE:','NRUE_RX_TO_TX_SLOTS:','DPDKRF_LIBRARY:','DPDKRF_INCLUDE_DIR:'))]
builds=['ran/build-dpdkrf','reference-gnb/build-reference','reference-ue/build-reference'] if ROLE=='gnb' else ['ran/build-dpdkrf','reference-ue-bin']
tokens=['DPDKRF_RX_SHIFT','DPDKRF_RX_AFTER_TUNE_SHIFT','DPDKRF hardware timestamp regressed','DPDKRF TX before RX epoch','force_256qam_off','RLC queue','PDCP data ind','UEthread_%d','REFERENCE_ONLY:']
for build in builds:
 for name in ['nr-softmodem','nr-uesoftmodem','liboai_dpdkrfdevif.so','libdfts.so','libldpc.so','libparams_libconfig.so','libdpdkrf.so']:
  f=root/build/name
  if not f.exists():continue
  data=f.read_bytes()
  info={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'mtime_ns':f.stat().st_mtime_ns,'strings_present':{t:t.encode() in data for t in tokens}}
  dynamic=subprocess.run(['readelf','-d',str(f)],capture_output=True,text=True,timeout=15)
  info['dynamic']=[line.strip() for line in dynamic.stdout.splitlines() if any(x in line for x in ['NEEDED','RUNPATH','RPATH'])]
  if name=='nr-uesoftmodem':
   asm=subprocess.run(['objdump','-d','-Mintel','--disassemble=init_context_synchro_nr',str(f)],capture_output=True,text=True,timeout=20)
   info['amp_init_disassembly']=asm.stdout
  if name=='liboai_dpdkrfdevif.so':
   info['defined_symbols']=[line for line in subprocess.run(['nm','-D','--defined-only',str(f)],capture_output=True,text=True,timeout=15).stdout.splitlines() if any(x in line for x in ['test_dpdkrf','device_init','trx_dpdkrf_set_freq'])]
  out['binaries'][build+'/'+name]=info
for name in ['evidence/reference-gnb-source-manifest.json','evidence/reference-ue-source-manifest.json','reference-ue-bin/source_manifest.json']:
 f=root/name
 if f.exists():out['manifests'][name]=json.loads(f.read_text())
for rel in ['deps-haswell/lib/librte_eal.so.21','driver-source/OAI_IF/libdpdkrf.so','driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so']:
 f=root/rel
 if f.exists():out['binaries'][rel]={'sha256':hashlib.sha256(f.read_bytes()).hexdigest(),'resolved':str(f.resolve())}
print(json.dumps(out))
'''.replace('ROOT',repr('/home/'+('yuzhuo' if a.role=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113')).replace('ROLE',repr(a.role))
encoded=base64.b64encode(script.encode()).decode()
result=run(a.role,"python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=90)
b=Path(__file__).parent
(b/('reference_readiness_'+a.role+'_raw.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
if result.get('exit')!=0:raise SystemExit(str(result))
out=json.loads(result['stdout']);(b/('reference_readiness_'+a.role+'.json')).write_text(json.dumps(out,indent=2),encoding='utf-8')
for name,x in out['binaries'].items():
 print(name,x['sha256'], {k:v for k,v in x.get('strings_present',{}).items() if v})
print('Build settings:',out['build_settings'])
