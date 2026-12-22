"""Strict registration/runtime guard for one isolated reference UE adapter.

The deployment helper seals REGISTRATION_SHA256 after a verified isolated build.
An unsealed module always refuses launch. This module never starts RF or changes
thread policy. Runtime full SHA checks are limited to critical libraries; other
registered DPDK files must retain deployment-time inode/size/mtime metadata.
"""
from pathlib import Path
import argparse,hashlib,json,os,re,time

REGISTRATION_SHA256 = '7b1b9b36aa859113c1b1fba727c4da680493b76c0de352758a54a41f89238db5'
ROOT = Path('/home/kong/fix_oran/hardware_migration_20261113')
NAME = 'ue-current-v2-reliable'
LOWER = 'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'
LOWER_SHA = '60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'
ADAPTER_SOURCE_SHA = '2f9d29a3d5e498d73f67b0aa7151c2ea56030b50e713d044a0b7b69e6a3ea817'
SOURCE_HASHES = {'dpdkrf_oai.c':ADAPTER_SOURCE_SHA,
 'dpdkrf_if.h':'5a63d295dd9e670dcec9b896305ffca9314ab0f26530d41c9509cf42cf052bc9',
 'dpdkrf_oai.h':'533f03d6daaab4e9fa9a5014ed4a8fe18690b68923d1fe2bf3dcd1fd446f996c',
 'dpdkrf_timestamp.h':'fec07008521764019b1216595e13bb394d6bf5bb18b9beaf5ee1910f8341f38d'}
ABI = {'device_size':3144,'config_size':9712,'device_enum':6,'openair0_cfg':1072,'priv':1120,
       'trx_start_func':1472,'trx_end_func':1568,'trx_read_func':1528,'trx_write_func':1512,
       'trx_set_freq_func':1584,'trx_set_gains_func':1592,'trx_stop_func':1576,'reOrder':1768}
REF = {
 'nr-uesoftmodem':'5a248a3223c09f87c5884557cf56314ff527e1e96d2d3548928fb975c5da5e82',
 'libldpc.so':'a55a81cd4c904d4ff0b69f9823b5cf69670505222fc6b37c88df578290ff0b6e',
 'libldpc_orig.so':'2a47ffeca468b6f800950af7290ebf30a13a9bef8697aece3c1599143a6e2771',
 'libdfts.so':'d31b6db744898f313aa63b2b74cdb03bbea820eda4006048581b2fefb9ddb1f4',
 'libparams_libconfig.so':'74aec1d83a00aa3668b57344dbf053c4800c1c5665edb9768ba5ecda11737ed1',
 'liboai_dpdkrfdevif.so':'090a4312b2e08d057218c4a39c9b42aa498b9573a3386725fee93a1a6b76d807',
 'liboai_device.so':'090a4312b2e08d057218c4a39c9b42aa498b9573a3386725fee93a1a6b76d807',
 'source_manifest.json':'24dee97f2c6fac8f9c7fa509fb790d87aeb7dcf98e9f371cb97e6b48528e3b4b'}

def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as stream:
  for chunk in iter(lambda:stream.read(1048576),b''):h.update(chunk)
 return h.hexdigest()

def file_id(path):
 s=path.stat();return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns]

def ticks(proc):return int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])

def validate_cli(a,platform=False):
 if not a.reference_reliable_v2:return
 assert a.ue_reference and not a.gnb_reference and not a.reference_current_io,'v2 requires only UE reference and excludes v1'
 if not platform:assert a.role=='ue','v2 is only a UE adapter'
 driver=(a.ue_driver or a.driver) if platform else a.driver
 assert driver=='rebuilt' and a.dpdk_haswell and a.ue_control_reliable,'v2 requires rebuilt Haswell transport and reliable control'
 assert a.ue_worker_profile=='e6' and a.ue_wide_cpus and not a.pcore_workers,'v2 comparison requires verified e6 workers'
 assert not a.cont_fo_comp and not a.ue_pipeline_variant and not a.harq_link_diag,'v2 excludes continuous CFO, pipeline variants and unsupported HARQ trace'
 assert a.pdcp_reordering_ms is None,'v2 PDCP experiment is not registered'
 assert getattr(a,'ue_ldpc_input_shift',None) is None,'v2 reference LDPC has no input-shift instrumentation, including explicit0'
 assert a.ue_ldpc_iterations is None,'v2 retains reference decoder iteration default'
 assert a.burst_tx,'v2 comparison preserves the baseline burst-TX mode'

def verify_package(root,full_hash=False):
 assert root==ROOT and root.resolve()==root,'Unexpected reference UE root'
 assert re.fullmatch('[0-9a-f]{64}',REGISTRATION_SHA256),'Unbuilt/unsealed reference v2 guard'
 package=root/'reference-current-io'/NAME
 assert package.resolve()==package and not package.is_symlink(),'Symlinked v2 package'
 registry=package/'registration.json'
 assert sha(registry)==REGISTRATION_SHA256,'v2 registration changed'
 reg=json.loads(registry.read_text())
 assert reg['version']==1 and reg['role']=='ue' and reg['name']==NAME
 assert reg['abi']==ABI and reg['source_hashes']==SOURCE_HASHES
 assert reg['reference_hashes']==REF and reg['lower_sha256']==LOWER_SHA
 assert reg['protected_reference_unchanged'] is True
 loader=package/'loader';adapter=loader/'liboai_dpdkrfdevif.so';alias=loader/'liboai_device.so'
 assert {p.name for p in loader.iterdir()}=={'liboai_dpdkrfdevif.so','liboai_device.so'}
 assert not adapter.is_symlink() and adapter.resolve()==adapter
 assert alias.is_symlink() and os.readlink(alias)=='liboai_dpdkrfdevif.so' and alias.resolve()==adapter
 assert sha(adapter)==reg['adapter_sha256'],'v2 adapter changed'
 for name,expected in REF.items():
  path=root/'reference-ue-bin'/name
  assert not path.is_symlink() and path.resolve()==path and sha(path)==expected,'Reference original changed: '+name
 assert sha(root/LOWER)==LOWER_SHA,'Current reliable transport changed'
 for rel,record in reg['dpdk_dependencies'].items():
  path=root/rel
  assert rel.startswith('deps-haswell/lib/') and path.name.startswith('librte_')
  assert path.resolve()==path and file_id(path)==record['identity'],'Registered DPDK dependency changed: '+rel
  if full_hash or path.name.startswith(('librte_eal.','librte_ethdev.')):
   assert sha(path)==record['sha256'],'Registered DPDK hash mismatch: '+rel
 assert any(Path(p).name.startswith('librte_eal.so') for p in reg['dpdk_dependencies'])
 return {'name':NAME,'registration_sha256':REGISTRATION_SHA256,'adapter_sha256':reg['adapter_sha256'],
         'directory':str(package),'loader':str(loader),'executable':str(root/'reference-ue-bin/nr-uesoftmodem'),
         'executable_sha256':REF['nr-uesoftmodem'],'lower_sha256':LOWER_SHA,'abi':ABI,
         'dpdk_dependencies':reg['dpdk_dependencies']}

def verify_manifest(root,manifest,require_runtime=True):
 package=verify_package(root)
 record=manifest.get('reference_reliable_v2')
 assert record and manifest['role']=='ue','Reference v2 session registration absent'
 for key in ('name','registration_sha256','adapter_sha256','executable','executable_sha256','loader','lower_sha256'):
  assert record[key]==package[key],'Reference v2 session differs from package: '+key
 if require_runtime:assert record.get('runtime_verified') is True,'Reference v2 maps not verified by launcher'
 command=manifest['command'];assert command[:2]==['taskset','-c'] and command[2]=='6-11' and command[3]==package['executable']
 assert manifest['files'][command[3]]==REF['nr-uesoftmodem']
 assert manifest['files'][str(root/LOWER)]==LOWER_SHA
 assert manifest['env'].get('DPDKRF_UE_CTRL_RELIABLE')=='1'
 assert manifest['experiment_options']['ue_worker_profile']=='e6'
 assert command[command.index('--thread-pool')+1]=='6,8,10,13,14,15'
 assert command[command.index('--loader.oai_device.shlibpath')+1]==package['loader']
 assert '--cont-fo-comp' not in command and '--continuous-tx' not in command
 assert manifest['env'].get('OAI_HARQ_LINK_DIAG')!='1'
 return package

def verify_thread_records(tasks):
 workers=[];actors=[]
 for t in tasks:
  name=t['comm'];m=re.fullmatch(r'Tpool(\d+)_(\d+)',name)
  if m:workers.append(dict(t,index=int(m[1]),cpu_name=int(m[2])))
  elif name.startswith('Tpool'):raise AssertionError('Unrecognized reference worker name: '+name)
  if name in ('DL__actor','UL__actor'):actors.append(t)
 workers.sort(key=lambda t:t['index']);expected=[6,8,10,13,14,15]
 assert len(workers)==6 and all(t['index']==i and t['cpu_name']==cpu and t['affinity']==[cpu]
  and t['scheduler']==os.SCHED_RR and t['priority']==97 for i,(t,cpu)in enumerate(zip(workers,expected))),'Reference e6 worker identity/policy mismatch'
 assert sum(t['comm']=='DL__actor'for t in actors)==4 and sum(t['comm']=='UL__actor'for t in actors)==2
 assert all(t['affinity']==list(range(6,12)) and t['scheduler']==os.SCHED_RR and t['priority']==97 for t in actors),'Reference actor affinity/policy mismatch'
 return {'workers':workers,'actors':actors,'verified':True}

def verify_live(root,work,manifest,require_runtime=True):
 package=verify_manifest(root,manifest,require_runtime)
 record=manifest['reference_reliable_v2'];assert record['case']==work.name and work==root/'private'/record['case'] and work.resolve()==work
 pid=int((work/'radio.pid').read_text());proc=Path('/proc')/str(pid)
 assert pid==record['pid'] and ticks(proc)==record['start_ticks'],'Reference UE process generation changed'
 assert (proc/'exe').resolve()==Path(package['executable']) and (proc/'cwd').resolve()==work
 assert [x.decode() for x in (proc/'cmdline').read_bytes().split(b'\0')if x]==manifest['command'][3:]
 map_text=(proc/'maps').read_text();assert '(deleted)'not in map_text,'Deleted mapping in reference UE'
 mapped={str(Path(line.split()[-1]).resolve())for line in map_text.splitlines()if line.split()[-1].startswith('/')}
 adapter=str(Path(package['loader'])/'liboai_dpdkrfdevif.so')
 required={package['executable'],adapter,str(root/LOWER),str(root/'reference-ue-bin/libldpc.so'),str(root/'reference-ue-bin/libdfts.so')}
 assert required<=mapped,'Missing registered reference PHY/adapter/transport mapping'
 assert not any(Path(x).is_relative_to(root/'ran/build-dpdkrf') for x in mapped),'Owned PHY library leaked into reference process'
 for x in mapped:
  path=Path(x)
  if path.name.startswith('librte_'):
   assert path.is_relative_to(root),'External DPDK mapping'
   rel=str(path.relative_to(root));assert rel in package['dpdk_dependencies'],'Unregistered DPDK mapping'
  if path.name.startswith(('libldpc','libdfts','liboai_')):
   allowed={adapter}|{str(root/'reference-ue-bin'/n)for n in REF if n.startswith(('libldpc','libdfts'))}
   assert x in allowed,'Unregistered PHY/adapter mapping: '+x
  if path.name=='libdpdkrf.so':assert x==str(root/LOWER),'Wrong lower driver mapping'
 tasks=[]
 for task in (proc/'task').iterdir():
  try:
   tid=int(task.name);tasks.append({'tid':tid,'comm':(task/'comm').read_text().strip(),
    'affinity':sorted(os.sched_getaffinity(tid)),'scheduler':os.sched_getscheduler(tid),'priority':os.sched_getparam(tid).sched_priority})
  except (FileNotFoundError,ProcessLookupError):continue
 threads=verify_thread_records(tasks)
 assert ticks(proc)==record['start_ticks'] and (proc/'exe').resolve()==Path(package['executable'])
 return {'verified':True,'case':work.name,'pid':pid,'start_ticks':record['start_ticks'],
         'registration_sha256':REGISTRATION_SHA256,'required_maps':sorted(required),'mapped_dpdk_count':sum(Path(x).name.startswith('librte_')for x in mapped),
         'thread_verification':threads,'verified_unix':time.time()}

def main():
 p=argparse.ArgumentParser();p.add_argument('case');a=p.parse_args()
 assert os.geteuid()==0 and re.fullmatch('[A-Za-z0-9_-]+',a.case)
 work=ROOT/'private'/a.case;manifest=json.loads((work/'manifest.json').read_text())
 if not manifest.get('reference_reliable_v2',{}).get('runtime_verified'):
  print(json.dumps({'verified':False,'status':'awaiting_launcher_mapping'}));return
 result=verify_live(ROOT,work,manifest)
 (work/'reference-v2-verification.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(result))

if __name__=='__main__':main()
