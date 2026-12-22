"""Static ABI and build-settings probe; no inferior execution or remote edits."""
from pathlib import Path
import base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
script=r'''
import json,pathlib,subprocess
r=pathlib.Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
out={}
fields=['openair0_cfg','priv','trx_start_func','trx_end_func','trx_read_func','trx_write_func','trx_set_freq_func','trx_set_gains_func','trx_stop_func','reOrder']
for repo in ['ran','reference-gnb','reference-ue']:
 build=r/repo/('build-dpdkrf' if repo=='ran' else 'build-reference')
 lib=build/'liboai_dpdkrfdevif.so'
 commands=['set auto-load off','set pagination off','p sizeof(openair0_device_t)','p sizeof(openair0_config_t)','p DPDKRF_DEV']+['p (long)&((openair0_device_t*)0)->'+f for f in fields]
 args=['gdb','-nx','-batch','-q',str(lib)]
 for command in commands:args+=['-ex',command]
 p=subprocess.run(args,capture_output=True,text=True,timeout=25)
 item={'gdb_abi_stdout':p.stdout,'gdb_abi_stderr':p.stderr,'gdb_exit':p.returncode,'ordered_query_fields':['sizeof(device)','sizeof(config)','DPDKRF_DEV']+fields,'build_flags':{},'pipeline_source':[]}
 for path in [build/'radio/DPDKRF/CMakeFiles/oai_dpdkrfdevif.dir/flags.make',build/'CMakeFiles/oai_dpdkrfdevif.dir/flags.make']:
  if path.exists():item['build_flags'][str(path)]=path.read_text()
 f=r/repo/'openair1/PHY/defs_nr_UE.h'
 if f.exists():item['pipeline_source']=[str(i)+':'+line for i,line in enumerate(f.read_text().splitlines(),1) if 'RX_TO_TX' in line]
 out[repo]=item
print(json.dumps(out))
'''
encoded=base64.b64encode(script.encode()).decode()
result=run('gnb',"python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=90)
Path(__file__).with_name('reference_abi_build_probe.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
if result.get('exit')==0:
 data=json.loads(result['stdout'])
 for name,item in data.items():
  print(name,item['gdb_abi_stdout'],item['gdb_abi_stderr'],item['pipeline_source'])
  for k,v in item['build_flags'].items():print(k,v)
else:print(result)
