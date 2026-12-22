"""Selected DPDKRF profile + finite SO101 application hold, without iperf."""
import argparse,json,os,re,subprocess,sys,time
from pathlib import Path
from so101_radio_profile import command,select,CURRENT_PROFILE,IDLE_PROFILE,AL8_PROFILE,TARGETED_BASE,LATENCY_PROFILE,UL_RANGE_PROFILE,BLIND_PARENTS,CONTROL_PARENTS,RX18_PROFILE
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'so101_migration_20261119/overrides/scripts'))
from demo_options import select as model_selection,step_budget

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('case')
 p.add_argument('--mode',choices=['replay','shadow','execute'],default='replay')
 p.add_argument('--recorded-lit-scene',action='store_true',help='Replay the checksum-locked illuminated camera/joint observation from November 19')
 p.add_argument('--image-feedback-ms',type=int,choices=[80],help='Test delay before the gNB DDS reader asks for missing fragments')
 p.add_argument('--image-tcp',choices=['bbr'],help='Select BBR only for the UE user-plane route to the gNB application')
 length=p.add_mutually_exclusive_group();length.add_argument('--seconds',type=int);length.add_argument('--steps',type=int)
 p.add_argument('--checkpoint',default='060000');p.add_argument('--action-steps',type=int,default=50)
 p.add_argument('--radio-profile',choices=['baseline','sync4','sync4_headroom','sync4_headroom_k6',LATENCY_PROFILE,UL_RANGE_PROFILE,*BLIND_PARENTS,*CONTROL_PARENTS,RX18_PROFILE,TARGETED_BASE,IDLE_PROFILE,AL8_PROFILE],default=CURRENT_PROFILE)
 p.add_argument('--onsite-confirmed',action='store_true',help='Use only after a fresh human scene-reset and attendance confirmation')
 p.add_argument('--readiness-case',help='Previously passed shadow case on this profile, required for execute')
 p.add_argument('--dry-run',action='store_true');a=p.parse_args()
 profile=select(a.radio_profile);PROFILE_SHA=profile['sha256']
 if a.recorded_lit_scene and a.mode!='replay':p.error('The recorded scene requires replay mode')
 if a.image_feedback_ms and a.mode=='execute':p.error('Fragment timing comparison requires shadow/replay')
 if a.image_tcp and a.mode=='execute':p.error('TCP comparison requires shadow/replay')
 if a.mode=='execute' and a.radio_profile in ('sync4_headroom_k6',LATENCY_PROFILE,UL_RANGE_PROFILE,*BLIND_PARENTS,*CONTROL_PARENTS,RX18_PROFILE,TARGETED_BASE,IDLE_PROFILE,AL8_PROFILE):
  p.error('Experimental timing profile is restricted to replay/shadow')
 selection=model_selection(ROOT/'so101_migration_20261119/overrides',a.checkpoint,a.action_steps)
 a.seconds=step_budget(a.steps,a.action_steps) if a.steps is not None else (a.seconds if a.seconds is not None else 30)
 readiness_launchers=None
 assert re.fullmatch('[A-Za-z0-9_-]{1,28}',a.case) and 10<=a.seconds<=1800
 if a.mode=='execute':
  assert a.onsite_confirmed and (a.steps is not None or a.seconds==30),'Execute requires fresh on-site confirmation and bounded steps or30seconds'
  assert a.readiness_case and re.fullmatch('[A-Za-z0-9_-]{1,28}',a.readiness_case),'Passed shadow readiness case required'
  ready=json.loads((ROOT/'so101_migration_20261119/evidence'/a.readiness_case/'application-result.json').read_text())
  assert ready.get('mode')=='shadow' and ready.get('execution_readiness') is True and ready.get('status')=='complete'
  assert ready['radio_profile_sha256']==PROFILE_SHA and 0<=time.time()-ready['ended_unix']<3600,'Shadow readiness expired or wrong profile'
  assert ready.get('selection')==selection,'Run a new passed shadow with this exact checkpoint and action horizon'
  readiness_launchers=ready.get('runtime_launcher_sha256')
  assert readiness_launchers and set(readiness_launchers)=={'gnb','ue'},'Run a fresh shadow with the radio epoch guard before execute'
 spec={'case':a.case,'mode':a.mode,'seconds':a.seconds,'steps':a.steps,'selection':selection,'operator_present':a.onsite_confirmed,
       'onsite_confirmed_unix':time.time() if a.onsite_confirmed else None,'profile_sha256':PROFILE_SHA,'radio_profile':a.radio_profile,'readiness_case':a.readiness_case,'readiness_launchers':readiness_launchers}
 if a.recorded_lit_scene:spec['recorded_lit_scene']=True
 if a.image_feedback_ms:spec['image_feedback_ms']=a.image_feedback_ms
 if a.image_tcp:spec['image_tcp']=a.image_tcp
 path=ROOT/'so101_migration_20261119'/'sessions'/(a.case+'.json')
 cmd=command(a.case,a.seconds,a.radio_profile)
 index=cmd.index('--radio-options');cmd[index:index]=['--so101-application',str(path)]
 if a.dry_run:print(json.dumps({'command':cmd,'application':spec,'RF_started':False,'iperf':False}));return 0
 assert not path.exists() and not (ROOT/'evidence'/(a.case+'-control')).exists(),'Unique case required'
 path.parent.mkdir(exist_ok=True);path.write_text(json.dumps(spec,indent=2)+'\n')
 # One local SO101 owner. The radio controller also rejects preexisting remote radios.
 with (path.parent/'controller.lock').open('a+b') as lock:
  if os.name=='nt':
   import msvcrt
   lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
  else:
   import fcntl;fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  return subprocess.call(cmd,cwd=ROOT)
if __name__=='__main__':raise SystemExit(main())
