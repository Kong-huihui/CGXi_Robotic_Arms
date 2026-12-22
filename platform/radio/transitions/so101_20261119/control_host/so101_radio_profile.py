"""Explicit SO101 radio profile selection; historical UL baseline stays immutable."""
import copy,hashlib,json
from pathlib import Path
import run_robot_uplink as baseline
ROOT=Path(__file__).resolve().parent
PLAN_SHA='9e3074b3fa9781831be58c2c3d5c8502dd434f9e0a0036974666b002f3747f37'
OLD_MAIN='4c91fc157a2cdbb3932c728b6bbd3f9dc60135d77d298491a82549f24971e20b'
NEW_MAIN='0a16dc645804ef8110d4095828bd23d43db6c1623c6f6f9a8d414aebf81da0b9'
def select(name='baseline'):
 assert name in ('baseline','sync4')
 raw=(baseline.PROFILE.parent/'selected-manifest-fields.json').read_bytes()
 assert hashlib.sha256(raw).hexdigest()==baseline.MANIFEST_SHA
 expected=json.loads(raw)
 if name=='baseline':return {'name':name,'sha256':baseline.PROFILE_SHA,'expected':expected}
 plan=ROOT/'so101_migration_20261119/sync4/install-plan.json'
 assert hashlib.sha256(plan.read_bytes()).hexdigest()==PLAN_SHA
 u=expected['ue'];p='/home/kong/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/nr-uesoftmodem'
 assert u['files'][p]==OLD_MAIN and u['env']['DPDKRF_UE_SYNC_IQ_GAIN']=='2' and u['experiment_options'].pop('ue_sync_iq_gain2') is True
 u['files'][p]=NEW_MAIN;u['env']['DPDKRF_UE_SYNC_IQ_GAIN']='4';u['experiment_options']['ue_sync_iq_gain4']=True
 definition={'name':name,'baseline_profile_sha256':baseline.PROFILE_SHA,'install_plan_sha256':PLAN_SHA,'expected':expected}
 digest=hashlib.sha256(json.dumps(definition,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 return {'name':name,'sha256':digest,'expected':expected}
def command(case,seconds,name='baseline'):
 select(name);args=baseline.command(case,seconds)
 if name=='sync4':
  assert args.count('--ue-sync-iq-gain2')==1;args[args.index('--ue-sync-iq-gain2')]='--ue-sync-iq-gain4'
 return args
