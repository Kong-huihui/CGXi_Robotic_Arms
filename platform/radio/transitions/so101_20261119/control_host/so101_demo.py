"""Manually select ACT checkpoint, total targets and per-inference action horizon."""
import argparse,datetime,json,subprocess,sys,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'so101_migration_20261119/overrides/scripts'))
from demo_options import select,step_budget

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--checkpoint',default='060000',help='Training step:020000/040000/060000/080000/100000')
 p.add_argument('--action-steps',type=int,default=50,help='Actions per inference,1..50; schema hash follows the selection')
 p.add_argument('--steps',type=int,help='Optional total action outputs; omit to keep the original30-second episode')
 p.add_argument('--execute',action='store_true',help='Run a30-second shadow first, then require typed RUN before physical execution')
 p.add_argument('--list',action='store_true',help='List cached checkpoints; no RF or robot')
 p.add_argument('--dry-run',action='store_true',help='Print the plan only; no RF or robot')
 args=p.parse_args();catalog=json.loads((ROOT/'so101_migration_20261119/overrides/configs/checkpoint-catalog.json').read_text())
 if args.list:
  for name,row in catalog['checkpoints'].items():print(name+'  model_id='+row['model_id'])
  return 0
 selection=select(ROOT/'so101_migration_20261119/overrides',args.checkpoint,args.action_steps);budget=step_budget(args.steps,args.action_steps) if args.steps is not None else 30
 stem='demo_'+datetime.datetime.now().strftime('%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:4]
 common=['--checkpoint',selection['checkpoint'],'--action-steps',str(args.action_steps)]
 def command(case,mode,length):return [sys.executable,'-u','-X','utf8',str(ROOT/'run_so101_on_dpdkrf.py'),case,'--mode',mode,*length,*common]
 length=['--steps',str(args.steps)] if args.steps is not None else ['--seconds','30']
 shadow=command(stem+'_s','shadow',['--seconds','30'] if args.execute else length)
 execution=command(stem+'_e','execute',length)+['--readiness-case',stem+'_s','--onsite-confirmed']
 print(json.dumps({'selection':selection,'total_steps':args.steps,'nominal_motion_seconds':args.steps/20 if args.steps is not None else 30,'session_deadline_seconds':budget,'execute_requested':args.execute,'automatic_retry':False,'automatic_standby':False},ensure_ascii=False,indent=2),flush=True)
 if args.dry_run:
  print(json.dumps({'shadow_command':shadow,'execute_command':execution if args.execute else None,'RF_started':False},indent=2));return 0
 try:
  rc=subprocess.call(shadow,cwd=ROOT)
  if rc or not args.execute:return rc
  evidence=json.loads((ROOT/'so101_migration_20261119/evidence'/(stem+'_s')/'application-result.json').read_text())
  if not evidence.get('execution_readiness'):
   print('Shadow did not pass the250ms action-gap/visibility gate. No physical execution.');return 2
  confirmation=input('\n确认已复位、运动区无人手/障碍、照明正常且你现场值守。输入 RUN 仅执行这一轮；其他输入退出：').strip()
  if confirmation!='RUN':print('Cancelled; no motor commands.');return 0
  return subprocess.call(execution,cwd=ROOT)
 except (KeyboardInterrupt,EOFError):
  print('Stopped/cancelled. Owning controller performs scoped cleanup; no retry.');return 130
if __name__=='__main__':raise SystemExit(main())
