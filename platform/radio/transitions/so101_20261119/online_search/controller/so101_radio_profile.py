"""Explicit SO101 radio profile selection; historical UL baseline stays immutable."""
import copy,hashlib,json
from pathlib import Path
import run_robot_uplink as baseline
ROOT=Path(__file__).resolve().parent
PLAN_SHA='9e3074b3fa9781831be58c2c3d5c8502dd434f9e0a0036974666b002f3747f37'
OLD_MAIN='4c91fc157a2cdbb3932c728b6bbd3f9dc60135d77d298491a82549f24971e20b'
NEW_MAIN='0a16dc645804ef8110d4095828bd23d43db6c1623c6f6f9a8d414aebf81da0b9'
HEADROOM_MAIN='9ecef4a8b5270c5cc242cbd660aa76df5aeffb31296fcdddf6b8cadb6b4d50be'
HEADROOM_PLAN_SHA='83a7226a42020099e9ee662793df4aad1c9a00fc2d926108b49edc21c501a2c6'
TARGETED_BASE='so101_targeted_al4_ul6'
IDLE_PROFILE='so101_targeted_idle1'
AL8_PROFILE='so101_targeted_twoal8'
CURRENT_PROFILE=AL8_PROFILE
TARGET_PLAN_SHA='65d8bee0b2614d62259ad442181ed7b184d4ca4f8156b533a233d596599e8daf'
TARGET_MAIN='ee64cf51af3c9f515ab1385e96687b0a387b50e1cd5b44a726a67a401545febe'
LATENCY_PROFILE='so101_latency_k8'
UL_RANGE_PROFILE='so101_latency_ul6_18'
BLIND_PROFILE='so101_blind'
BLIND_K8='so101_blind_k8'
BLIND_UL_RANGE='so101_blind_ul6_18'
BLIND_PARENTS={BLIND_PROFILE:'sync4_headroom',BLIND_K8:LATENCY_PROFILE,BLIND_UL_RANGE:UL_RANGE_PROFILE}
CONTROL_PARENTS={'so101_blind_al4':BLIND_K8,'so101_blind_al4_ul6':BLIND_UL_RANGE}
RX18_PROFILE='so101_blind_al4_rx18'
BLIND_PLAN_SHA='f8a12f7942195221c331e9e88cb09a2b914f34a683faad4dd2f8888179ef6b93'
BLIND_MAIN='5199439e09ed58c4097b56d35722c3c56c80fb358e8c7100605271da0fd4391d'
def select(name='baseline'):
 if name in (IDLE_PROFILE,AL8_PROFILE):
  file,digest,parent_name=(('idle-plan.json','bf3fa993292c64d0e7d969dcef2307be35bb62ab27b8d2d62de1ddbc630a471f',TARGETED_BASE) if name==IDLE_PROFILE else
                           ('al8-plan.json','f33f8aa88a13521800be3ab18b06d19bf3d37ba3cfdf236a2b3dca64e92acd1e',IDLE_PROFILE))
  parent=select(parent_name)
  raw=(ROOT/'so101_migration_20261119/online_recovery'/file).read_bytes()
  assert hashlib.sha256(raw).hexdigest()==digest
  plan=json.loads(raw);expected=copy.deepcopy(parent['expected'])
  files=expected['gnb']['files'];path='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/CASE/run.conf'
  assert files[path]==plan['config_before'];files[path]=plan['config_after']
  if name==IDLE_PROFILE:expected['gnb']['experiment_options']['so101_idle_frames']=1
  else:expected['gnb']['experiment_options']['so101_uess_candidates']=plan['candidates']
  definition={'name':name,'parent':parent['sha256'],'expected':expected}
  return {'name':name,'sha256':hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'expected':expected}
 if name==TARGETED_BASE:
  parent=select('so101_blind_al4_ul6')
  raw=(ROOT/'so101_migration_20261119/online_recovery/install-plan.json').read_bytes()
  assert hashlib.sha256(raw).hexdigest()==TARGET_PLAN_SHA
  rel='ran/build-dpdkrf/nr-uesoftmodem';entry=json.loads(raw)['files'][rel]
  expected=copy.deepcopy(parent['expected']);files=expected['ue']['files'];exe='/home/kong/fix_oran/hardware_migration_20261113/'+rel
  assert files[exe]==entry['before']==BLIND_MAIN and entry['after']==TARGET_MAIN
  files[exe]=TARGET_MAIN
  definition={'name':name,'parent':parent['sha256'],'install_plan_sha256':TARGET_PLAN_SHA,'expected':expected}
  return {'name':name,'sha256':hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'expected':expected}
 if name==RX18_PROFILE:
  parent=select('so101_blind_al4_ul6')
  expected=copy.deepcopy(parent['expected'])
  cmd=expected['ue']['command'];i=cmd.index('--ue-rxgain')+1
  assert cmd[i]=='30';cmd[i]='18'
  definition={'name':name,'parent':parent['sha256'],'expected':expected}
  return {'name':name,'sha256':hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'expected':expected}
 if name in CONTROL_PARENTS:
  parent=select(CONTROL_PARENTS[name])
  expected=copy.deepcopy(parent['expected'])
  config='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/CASE/run.conf'
  raw=(ROOT/'so101_migration_20261119/online_search/pdcch-plan.json').read_bytes()
  assert hashlib.sha256(raw).hexdigest()=='5f4b4f8a27508c3ce460f2d55f0e29ec7cf4f8c58802fc11a8c20978ac19650c'
  plan=json.loads(raw)
  expected['gnb']['files'][config]=plan['config_digests'][expected['gnb']['files'][config]]
  options=expected['gnb']['experiment_options']
  assert options.pop('uess_al2_candidates')==4
  options['so101_uess_candidates']=[0,0,4,0,0]
  definition={'name':name,'parent':parent['sha256'],'expected':expected}
  return {'name':name,'sha256':hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'expected':expected}
 if name in BLIND_PARENTS:
  parent=select(BLIND_PARENTS[name])
  plan=ROOT/'so101_migration_20261119/online_search/install-plan.json'
  raw=plan.read_bytes()
  assert hashlib.sha256(raw).hexdigest()==BLIND_PLAN_SHA
  entry=json.loads(raw)['files']['ran/build-dpdkrf/nr-uesoftmodem']
  expected=copy.deepcopy(parent['expected'])
  exe='/home/kong/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/nr-uesoftmodem'
  assert expected['ue']['files'][exe]==entry['before']==HEADROOM_MAIN and entry['after']==BLIND_MAIN
  expected['ue']['files'][exe]=entry['after']
  definition={'name':name,'parent':parent['sha256'],'install_plan_sha256':BLIND_PLAN_SHA,'expected':expected}
  return {'name':name,'sha256':hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'expected':expected}
 if name==UL_RANGE_PROFILE:
  parent=select(LATENCY_PROFILE)
  expected=copy.deepcopy(parent['expected'])
  cfg='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/CASE/run.conf'
  assert expected['gnb']['files'][cfg]=='2ea5ef4e63ed62ba13e3bc7b8d672a8ed1e0de61dc4a653179bc8946d39816d7'
  expected['gnb']['files'][cfg]='c94a4d48ebdab8c0490632393d472be526f59e49a97523a36040baa1be0ad538'
  expected['gnb']['experiment_options']['so101_ul_mcs_range']=[6,18]
  definition={'name':name,'parent':parent['sha256'],'expected':expected}
  return {'name':name,'sha256':hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'expected':expected}
 if name==LATENCY_PROFILE:
  parent=select('sync4_headroom')
  expected=copy.deepcopy(parent['expected'])
  cfg='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/CASE/run.conf'
  assert expected['gnb']['files'][cfg]=='5690848f6c8a740ca5ea2d168f452d6a62405e98a665ac2b72f791835f96bb88'
  expected['gnb']['files'][cfg]='2ea5ef4e63ed62ba13e3bc7b8d672a8ed1e0de61dc4a653179bc8946d39816d7'
  definition={'name':name,'parent':parent['sha256'],'min_rxtxtime':8,'tdd_profile':'dl5ul4','expected':expected}
  return {'name':name,'sha256':hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'expected':expected}
 if name=='sync4_headroom_k6':
  parent=select('sync4_headroom');expected=copy.deepcopy(parent['expected'])
  raw=(ROOT/'so101_migration_20261119/latency_review/k6-profile.json').read_bytes()
  assert hashlib.sha256(raw).hexdigest()=='1decaa17db52006eaa654272400fb4d68855364790545c941a9a134fc61b149c'
  timing=json.loads(raw);cfg='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/CASE/run.conf'
  assert expected['gnb']['files'][cfg]==timing['config_before_sha256']
  expected['gnb']['files'][cfg]=timing['config_after_sha256']
  definition={'name':name,'parent_profile_sha256':parent['sha256'],'timing':timing,'expected':expected}
  return {'name':name,'sha256':hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'expected':expected}
 assert name in ('baseline','sync4','sync4_headroom')
 raw=(baseline.PROFILE.parent/'selected-manifest-fields.json').read_bytes()
 assert hashlib.sha256(raw).hexdigest()==baseline.MANIFEST_SHA
 expected=json.loads(raw)
 if name=='baseline':return {'name':name,'sha256':baseline.PROFILE_SHA,'expected':expected}
 plan_sha=HEADROOM_PLAN_SHA if name=='sync4_headroom' else PLAN_SHA
 plan=ROOT/('so101_migration_20261119/sync_headroom/install-plan.json' if name=='sync4_headroom' else 'so101_migration_20261119/sync4/install-plan.json')
 assert hashlib.sha256(plan.read_bytes()).hexdigest()==plan_sha
 u=expected['ue'];p='/home/kong/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/nr-uesoftmodem'
 assert u['files'][p]==OLD_MAIN and u['env']['DPDKRF_UE_SYNC_IQ_GAIN']=='2' and u['experiment_options'].pop('ue_sync_iq_gain2') is True
 u['files'][p]=HEADROOM_MAIN if name=='sync4_headroom' else NEW_MAIN;u['env']['DPDKRF_UE_SYNC_IQ_GAIN']='4';u['experiment_options']['ue_sync_iq_gain4']=True
 definition={'name':name,'baseline_profile_sha256':baseline.PROFILE_SHA,'install_plan_sha256':plan_sha,'expected':expected}
 digest=hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 return {'name':name,'sha256':digest,'expected':expected}
def command(case,seconds,name='baseline'):
 if name==AL8_PROFILE:
  select(name)
  return [*command(case,seconds,IDLE_PROFILE),'--so101-two-al8']
 if name==IDLE_PROFILE:
  select(name)
  return [*command(case,seconds,TARGETED_BASE),'--so101-idle-frame']
 if name==TARGETED_BASE:
  select(name)
  return command(case,seconds,'so101_blind_al4_ul6')
 if name==RX18_PROFILE:
  select(name)
  args=command(case,seconds,'so101_blind_al4_ul6')
  assert '--rxgain' not in args
  return [*args,'--rxgain','18']
 if name in CONTROL_PARENTS:
  select(name)
  args=command(case,seconds,CONTROL_PARENTS[name]);i=args.index('--uess-al2-candidates')
  assert args[i+1]=='4';args[i:i+2]=['--so101-control-al4']
  return args
 if name in BLIND_PARENTS:
  select(name)
  return command(case,seconds,BLIND_PARENTS[name])
 if name==UL_RANGE_PROFILE:
  select(name)
  return [*command(case,seconds,LATENCY_PROFILE),'--so101-ul-mcs-range']
 select(name);args=baseline.command(case,seconds)
 if name in ('sync4','sync4_headroom','sync4_headroom_k6',LATENCY_PROFILE):
  assert args.count('--ue-sync-iq-gain2')==1;args[args.index('--ue-sync-iq-gain2')]='--ue-sync-iq-gain4'
 if name=='sync4_headroom_k6':
  assert args.count('--min-rxtxtime')==1 and args[args.index('--min-rxtxtime')+1]=='4'
  args[args.index('--min-rxtxtime')+1]='6'
 if name==LATENCY_PROFILE:
  for flag,old,new in [('--min-rxtxtime','4','8'),('--tdd-profile','dl3ul6s10','dl5ul4')]:
   assert args.count(flag)==1 and args[args.index(flag)+1]==old
   args[args.index(flag)+1]=new
 return args
