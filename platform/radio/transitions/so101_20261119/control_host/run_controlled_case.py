"""Run one bounded RF case using pre-established SSH command channels.

Keeps each authenticated command channel open before RF starts, avoiding a new
PAM/logind session for every observation. No SSH/PAM system settings are changed.
"""
import argparse,json,runpy,sys,threading,time,shlex,re
from pathlib import Path
import remote_ops

p=argparse.ArgumentParser()
p.add_argument('name')
p.add_argument('--measure-seconds',type=int,default=60)
p.add_argument('--streams',type=int,default=1)
p.add_argument('--congestion',choices=['cubic','bbr'],default='cubic')
p.add_argument('--direction',choices=['dl','ul'],default='dl')
p.add_argument('--recovery-cycles',type=int,choices=range(4),default=0)
p.add_argument('--outage-seconds',type=int,choices=range(10,61),default=30)
p.add_argument('--pre-recovery-tcp-seconds',type=int,choices=[0,20,60],default=0)
p.add_argument('--followup-congestion',choices=['bbr','cubic'],action='append',default=[])
p.add_argument('--udp-mbps',type=int,default=0,help='Diagnostic offered rate only; UDP never passes TCP acceptance')
p.add_argument('--tcp-mbps',type=int,default=0,help='Explicit application-paced TCP load; not an unlimited capacity test')
p.add_argument('--upf-buffer',action='store_true',help='UPF-only4MiBrequest, restoreoriginalgetter in finally')
p.add_argument('--so101-application',help='Reviewed application JSON: no throughput generator is launched')
p.add_argument('--thread-profile',choices=['rlc6','pdcp6','uerxnormal','gtp2','timer6','gnbpollrr','uepollrr','uepdcp12'],action='append',default=[])
p.add_argument('--radio-options',nargs=argparse.REMAINDER,default=[])
a=p.parse_args()
assert re.fullmatch('[a-zA-Z0-9_-]+',a.name)
assert 10<=a.measure_seconds<=3600
assert not a.recovery_cycles or (a.direction=='dl' and a.streams==1 and not a.udp_mbps)
assert not a.pre_recovery_tcp_seconds or a.recovery_cycles, 'Pre-outage TCP requires recovery cycles'
assert len(a.followup_congestion)<=2 and (not a.followup_congestion or not a.udp_mbps), 'At most two TCP followups'
assert not (a.pre_recovery_tcp_seconds or a.followup_congestion) or not any(x in a.radio_options for x in ('--gnb-reference','--ue-reference')), 'Paired measurements support owned main executables only'
assert len(a.thread_profile)==len(set(a.thread_profile)), 'Duplicate thread profiles would invalidate the saved original settings'
assert 0<=a.udp_mbps<=300 and (not a.udp_mbps or a.streams==1)
assert 0<=a.tcp_mbps<=300 and (not a.tcp_mbps or (a.streams==1 and not a.udp_mbps and not a.recovery_cycles and not a.followup_congestion and not a.pre_recovery_tcp_seconds))
assert '--seconds' not in a.radio_options
if a.so101_application:
 assert not (a.recovery_cycles or a.pre_recovery_tcp_seconds or a.followup_congestion or a.udp_mbps or a.tcp_mbps)
if '--force-ul-64qam' in a.radio_options:
 assert not (a.pre_recovery_tcp_seconds or a.followup_congestion), 'UL table paired traffic is not enabled'
 if a.recovery_cycles:
  assert a.recovery_cycles==1 and '--gnb-rx-digital-shift' in a.radio_options and '--tdd-profile' in a.radio_options
  assert a.radio_options[a.radio_options.index('--gnb-rx-digital-shift')+1]=='3'
  assert a.radio_options[a.radio_options.index('--tdd-profile')+1] in ('dl7ul2','dl5ul4','dl3ul6s10')
  assert '--ul-transform-precoding' not in a.radio_options, 'Recovery validation currently covers CP-OFDM only'
 assert '--gnb-ul-outcome-diag' in a.radio_options
 assert not any(x in a.radio_options for x in ('--gnb-reference','--ue-reference','--reference-current-io','--prach-capture','--ue-private-llr-capture','--iq-diagnostics'))
bridge=r'''
import sys,json,subprocess,time
for line in sys.stdin:
 try:
  request=json.loads(line)
  start=time.monotonic()
  r=subprocess.run(request['command'],shell=True,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=request['timeout'])
  result={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'remote_elapsed_seconds':time.monotonic()-start}
 except Exception as e:
  result={'error':type(e).__name__+': '+str(e)}
 print(json.dumps(result),flush=True)
'''
clients={};pipes={};locks={r:threading.Lock() for r in ('gnb','ue')}
records=[]
extra_gnb_cases=[]
gnb_measurement_case=a.name
continuity_cases={}
upf_buffer_attempted=False
upf_state='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/'+a.name+'/upf-buffer.json'
upf_helper='/home/yuzhuo/fix_oran/hardware_migration_20261113/scripts/upf_socket_rcvbuf.py'
outcome={'case':a.name,'started_unix':time.time(),'measurement':'not_started','cleanup':'not_started'}
paired=bool(a.pre_recovery_tcp_seconds or a.followup_congestion)
identity_ledger={}
if paired:
 outcome['paired_measurements']={'pre_recovery_tcp_seconds':a.pre_recovery_tcp_seconds,
   'followup_congestion':a.followup_congestion,'followup_seconds':60,'phases':[],
   'identity_verified':False,'primary_case':a.name+'-tcp',
   'scope':'Separate measurements, never stitched. UE identity fixed; gNB PID may change only for explicit recovery cases.'}
secrets=[x[2] for x in remote_ops.credentials().values()]
def persistent_run(role,command,timeout=60):
 if role not in pipes:raise ValueError('Only owned radio hosts are connected')
 with locks[role]:
  incoming,outgoing,errors=pipes[role]
  outgoing.channel.settimeout(timeout+15)
  start=time.time()
  incoming.write(json.dumps({'command':command,'timeout':timeout})+'\n');incoming.flush()
  line=outgoing.readline()
  if not line:raise RuntimeError('Persistent SSH bridge closed on '+role)
  value=json.loads(line);value['host']=role
  for field in ('stdout','stderr','error'):
   if field in value:
    for secret in secrets:
     pattern=re.escape(secret) if len(secret)>=6 else r'(?<![\w])'+re.escape(secret)+r'(?![\w])'
     value[field]=re.sub(pattern,'[REDACTED]',value[field])
  records.append({'role':role,'started_unix':start,'elapsed_seconds':time.time()-start,'exit':value.get('exit'),'error':value.get('error')})
  return value
def record_measurement_identity(args,phase):
 def option(name,default=None):return args[args.index(name)+1] if name in args else default
 sessions={'ue':option('--radio-session'),'gnb':option('--gnb-radio-session',option('--radio-session'))}
 assert sessions['ue']==a.name and sessions['gnb'] in [a.name,*extra_gnb_cases], 'Unexpected measured radio session'
 result_path=Path('evidence')/args[0]/'result.json'
 result=json.loads(result_path.read_text(encoding='utf-8'))
 assert result['name']==args[0] and result['requested_seconds']==int(option('--seconds'))
 assert result['protocol']=='TCP' and result['congestion']==option('--congestion') and result['direction']==option('--direction')
 assert result['streams']==int(option('--streams'))
 identities={}
 for role,session in sessions.items():
  shots=[result[key]['radio_threads'][role] for key in ('transport_before','transport_after')]
  values=[]
  for shot in shots:
   assert shot.get('role')==role and shot.get('case')==session and not shot.get('error') and shot.get('status')!='failed', 'Invalid radio snapshot'
   assert type(shot.get('pid')) is int and shot['pid']>1
   assert type(shot.get('process_start_ticks')) is int and shot['process_start_ticks']>0
   assert re.fullmatch('[0-9a-f]{64}',shot.get('exe_sha256','')) and re.fullmatch('[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}',shot.get('boot_id',''))
   expected_exe='/home/'+('yuzhuo' if role=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/'+('nr-softmodem' if role=='gnb' else 'nr-uesoftmodem')
   assert shot.get('exe')==expected_exe, 'Unexpected measured executable'
   values.append({key:shot[key] for key in ('pid','process_start_ticks','exe','exe_sha256','boot_id')})
  assert values[0]==values[1], 'Radio identity changed during '+args[0]
  key=role+':'+session
  if key in identity_ledger:assert identity_ledger[key]==values[0], 'Radio identity changed between measurements'
  for prior_key,prior in identity_ledger.items():
   if prior_key.startswith(role+':'):
    assert all(prior[k]==values[0][k] for k in ('exe','exe_sha256','boot_id')), 'Radio binary or host changed across recovery'
  identity_ledger[key]=values[0];identities[role]={'case':session,**values[0]}
 phase.update(status='recorded',result=str(result_path),radio_identity=identities,
   full_window=result.get('full_window') is True,error=result.get('error'),receiver_mbps=result.get('receiver_mbps'),
   requested_seconds=result['requested_seconds'],congestion=result['congestion'])
 assert result.get('full_window') is True and not result.get('error'), 'Incomplete paired TCP window: '+args[0]

def invoke(script,args):
 phase=None
 if paired and script=='measure_throughput.py':
  phase={'case':args[0],'status':'started','primary':args[0]==a.name+'-tcp'}
  outcome['paired_measurements']['phases'].append(phase)
 try:
  sys.argv=[script,*args]
  runpy.run_path(str(Path(__file__).with_name(script)),run_name='__main__')
  if phase is not None:record_measurement_identity(args,phase)
 except BaseException as error:
  if phase is not None:phase.update(status='failed',failure={'type':type(error).__name__,'message':str(error)})
  raise
try:
 for role in ('gnb','ue'):
  clients[role]=remote_ops.connect(role)
  clients[role].get_transport().set_keepalive(10)
  pipes[role]=clients[role].exec_command('python3 -u -c '+shlex.quote(bridge),timeout=20)
  assert persistent_run(role,'true',10).get('exit')==0
 print('Established both SSH command channels before RF launch',flush=True)
 remote_ops.run=persistent_run
 clock_samples={}
 for role in ('gnb','ue'):
  samples=[]
  for _ in range(3):
   local_before=time.time_ns()
   reply=persistent_run(role,'python3 -c '+shlex.quote('import time; print(time.time_ns())'),10)
   local_after=time.time_ns()
   assert reply.get('exit')==0,reply
   remote_ns=int(reply['stdout'].strip())
   samples.append({'host_ahead_seconds':(remote_ns-(local_before+local_after)/2)/1e9,
                   'round_trip_seconds':(local_after-local_before)/1e9,
                   'local_midpoint_unix':(local_before+local_after)/2e9})
  clock_samples[role]={'selected':min(samples,key=lambda x:x['round_trip_seconds']),'samples':samples}
 outcome['pre_rf_clock_calibration']=clock_samples
 try:
  extra_measurements=(1 if a.pre_recovery_tcp_seconds else 0)+len(a.followup_congestion)
  session_seconds=max(240,a.measure_seconds+150+a.recovery_cycles*(a.outage_seconds+240)
                      +a.pre_recovery_tcp_seconds+60*len(a.followup_congestion)+30*extra_measurements)
  if a.so101_application:
   session_seconds=max(420,a.measure_seconds+360) # attach + model warmup + discovery + app-first cleanup
  invoke('platform_control.py',['start',a.name,'--seconds',str(session_seconds),*a.radio_options])
  for profile in a.thread_profile:
   role='gnb' if profile in ['rlc6','pdcp6','gtp2','timer6','gnbpollrr'] else 'ue'
   helper_profile='pollrr' if profile in ['gnbpollrr','uepollrr'] else ('pdcp12' if profile=='uepdcp12' else profile)
   user='yuzhuo' if role=='gnb' else 'kong'
   command=f'sudo -n python3 /home/{user}/fix_oran/hardware_migration_20261113/scripts/owned_thread_tuning.py {role} {a.name} apply --profile {helper_profile}'
   tuned=persistent_run(role,command,15)
   assert tuned.get('exit')==0,tuned
   print(tuned['stdout'],flush=True)
  if a.upf_buffer:
   upf_buffer_attempted=True
   tuned=persistent_run('gnb',f'sudo -n python3 {upf_helper} --apply --state {upf_state}',30)
   assert tuned.get('exit')==0,tuned
   state=json.loads(tuned['stdout'])
   assert state['actual_effective']==8388608
   outcome['upf_buffer']='applied_8388608'
   print('UPF buffer getter212992 ->8388608; restoration record saved',flush=True)
  if '--gnb-reference' in a.radio_options:
   verified=persistent_run('gnb', 'sudo -n python3 /home/yuzhuo/fix_oran/hardware_migration_20261113/scripts/reference_gnb_live.py '+a.name, 30)
   assert verified.get('exit')==0,verified
   proof=json.loads(verified['stdout']);assert proof['verified'],proof
   outcome['reference_gnb_verification']=proof
   print('REFERENCE_GNB_CURRENT_IO_AND_PROFILES_VERIFIED',flush=True)
  if a.pre_recovery_tcp_seconds:
   invoke('measure_throughput.py',[a.name+'-before-outage-tcp','--seconds',str(a.pre_recovery_tcp_seconds),
     '--streams',str(a.streams),'--congestion',a.congestion,'--direction',a.direction,'--radio-session',a.name])
  if a.recovery_cycles:
   from recovery_probe import run_cycles
   gnb_measurement_case=run_cycles(persistent_run,invoke,a.name,a.recovery_cycles,a.outage_seconds,a.thread_profile,extra_gnb_cases,outcome)
  if a.measure_seconds>=600:
   for role,session in [('gnb',gnb_measurement_case),('ue',a.name)]:
    user='yuzhuo' if role=='gnb' else 'kong'
    root=f'/home/{user}/fix_oran/hardware_migration_20261113'
    # Recovery launches create a root-owned private directory. Open the log
    # inside the privileged process, so shell redirection cannot fail silently
    # before sudo while a trailing background echo still reports success.
    import hashlib
    monitor_values={'root':root,'role':role,'case':session,'seconds':a.measure_seconds+(200 if a.so101_application else 90),
                    'helper_sha256':hashlib.sha256(Path(__file__).with_name('continuity_monitor.py').read_bytes()).hexdigest()}
    from continuity_launch import LAUNCH
    monitor_code='import json\nv='+repr(monitor_values)+'\n'+LAUNCH
    command='sudo -n python3 -B -c '+shlex.quote(monitor_code)
    monitored=persistent_run(role,command,15)
    assert monitored.get('exit')==0,monitored
    launched=json.loads(monitored['stdout'])
    assert launched['role']==role and launched['case']==session and launched['pid']>1
    assert launched['helper_sha256']==monitor_values['helper_sha256']
    outcome.setdefault('continuity_launches',{})[role]=launched
    continuity_cases[role]=session
    ready_deadline=time.monotonic()+20
    while time.monotonic()<ready_deadline:
     checked=persistent_run(role,f'sudo -n cat {root}/private/{session}/continuity-memory-ready.json',10)
     if checked.get('exit')==0:
      import hashlib
      ready=json.loads(checked['stdout'])
      assert ready['role']==role and ready['case']==session and ready['samples']==1
      assert ready['helper_sha256']==hashlib.sha256(Path(__file__).with_name('continuity_monitor.py').read_bytes()).hexdigest()
      break
     time.sleep(.5)
    else:raise RuntimeError('Continuity monitor failed to initialize on '+role)
   outcome['continuity_monitors']=dict(continuity_cases)
  outcome['measurement']='started'
  measurement_args=[a.name+('-udp' if a.udp_mbps else '-tcp'),'--seconds',str(a.measure_seconds),'--streams',str(a.streams),'--congestion',a.congestion,'--direction',a.direction,'--radio-session',a.name]
  if gnb_measurement_case!=a.name: measurement_args+=['--gnb-radio-session',gnb_measurement_case]
  if a.udp_mbps: measurement_args+=['--udp-mbps',str(a.udp_mbps)]
  if a.tcp_mbps: measurement_args+=['--tcp-mbps',str(a.tcp_mbps)]
  if a.so101_application:
   from so101_application_session import run_application
   outcome['application']=run_application(persistent_run,a.name,a.so101_application,a.measure_seconds)
  else:
   invoke('measure_throughput.py',measurement_args)
  outcome['measurement']='completed'
  for index,congestion in enumerate(a.followup_congestion,1):
   # Supplemental windows use the same-process endpoint ledger. A long primary
   # monitor remains bounded to primary+90s; it does not certify these followups.
   followup=[a.name+'-followup'+str(index)+'-tcp','--seconds','60','--streams',str(a.streams),
             '--congestion',congestion,'--direction',a.direction,'--radio-session',a.name]
   if gnb_measurement_case!=a.name:followup+=['--gnb-radio-session',gnb_measurement_case]
   invoke('measure_throughput.py',followup)
  if paired:
   outcome['paired_measurements']['identity_verified']=True
   outcome['paired_measurements']['identities']=identity_ledger
  if '--harq-link-diag' in a.radio_options:
   # Give bounded asynchronous diagnostic collectors time to flush their queues.
   time.sleep(1.2)
   outcome['harq_collector_flush_seconds']=1.2
 except BaseException as error:
  outcome['failure']={'type':type(error).__name__,'message':str(error)}
  raise
 finally:
  recovery_cleanup_errors=[]
  if extra_gnb_cases:
   from recovery_probe import stop_gnb
   for recovery_case in reversed(extra_gnb_cases):
    try:
     stop_gnb(persistent_run,recovery_case)
    except Exception as error:
     recovery_cleanup_errors.append({'case':recovery_case,'type':type(error).__name__,'message':str(error)})
  try:
   invoke('platform_control.py',['stop',a.name])
   outcome['cleanup']='requires_inspection' if recovery_cleanup_errors else 'owned_supervisors_exited'
  except Exception as error:
   outcome['cleanup']='requires_inspection'
   print('Cleanup requires inspection',type(error).__name__,str(error),flush=True)
  if recovery_cleanup_errors:
   outcome['recovery_cleanup_errors']=recovery_cleanup_errors
   print('Recovery cleanup requires inspection',json.dumps(recovery_cleanup_errors),flush=True)
  if upf_buffer_attempted:
   restored=persistent_run('gnb',f'if sudo -n test -f {upf_state}; then sudo -n python3 {upf_helper} --restore --state {upf_state}; else echo NO_SNAPSHOT_NO_MUTATION; fi',30)
   outcome['upf_buffer']='restored_original_getter' if restored.get('exit')==0 else 'restore_requires_inspection'
   assert restored.get('exit')==0,restored
   print('UPF original receive-buffer getter restored',flush=True)
  if '--verify-gnb-rx-burst' in a.radio_options and '--rx-burst-limit' in a.radio_options:
   burst_limit=int(a.radio_options[a.radio_options.index('--rx-burst-limit')+1])
   if burst_limit!=64 or '--gnb-rx-digital-shift' in a.radio_options:
    final_burst={'limit':burst_limit,'passed':False,'cases':{}}
    outcome['gnb_rx_burst_final']=final_burst
    for radio_case in [a.name,*extra_gnb_cases]:
     try:
      verified=persistent_run('gnb',f'sudo -n python3 /home/yuzhuo/fix_oran/hardware_migration_20261113/scripts/verify_gnb_rx_burst.py {radio_case} --limit {burst_limit} --after-stop',20)
      proof=json.loads(verified['stdout'])
      assert verified.get('exit')==0 and proof.get('verified') is True and proof.get('phase')=='after_stop'
      assert proof.get('case')==radio_case and proof.get('limit')==burst_limit and proof.get('same_generation_stopped') is True
      final_burst['cases'][radio_case]=proof
     except Exception as error:
      final_burst['cases'][radio_case]={'verified':False,'error':type(error).__name__+': '+str(error)}
    final_burst['passed']=all(x.get('verified') is True for x in final_burst['cases'].values())
  if '--gnb-ul-outcome-diag' in a.radio_options:
   # Observation postflight follows all stop/restore attempts and never bypasses cleanup.
   final_ul={'passed':False,'cases':{}}
   outcome['gnb_ul_outcome_final']=final_ul
   for radio_case in [a.name,*extra_gnb_cases]:
    try:
     root='/home/yuzhuo/fix_oran/hardware_migration_20261113'
     observed=persistent_run('gnb',f'sudo -n python3 {root}/scripts/gnb_ul_outcome_diag.py {radio_case} --final-only',25)
     final=json.loads(observed['stdout'])
     assert observed.get('exit')==0 and final.get('snapshot_present') is True and final.get('live_identity_verified') is True and final.get('case')==radio_case,final
     previous=persistent_run('gnb',f'sudo -n cat {root}/private/{radio_case}/ul-outcome-verification.json',15)
     live=json.loads(previous['stdout'])
     assert previous.get('exit')==0 and live.get('state_verified') is True and live.get('case')==radio_case,live
     final_ul['cases'][radio_case]={'verified':True,'case':radio_case,'live':live,'final':final}
    except Exception as error:
     final_ul['cases'][radio_case]={'verified':False,'case':radio_case,'error':type(error).__name__+': '+str(error)}
   final_ul['passed']=all(x.get('verified') is True for x in final_ul['cases'].values())
  if '--force-ul-64qam' in a.radio_options:
   try:
    checked=persistent_run('ue',f'sudo -n python3 /home/kong/fix_oran/hardware_migration_20261113/scripts/ul_mcs_table_guard.py {a.name} --final-only',25)
    final=json.loads(checked['stdout'])
    assert checked.get('exit')==0 and final.get('verified') is True and final.get('phase')=='after_stop' and final.get('case')==a.name and final.get('same_generation_stopped') is True and final.get('log_prefix_verified') is True,final
    outcome['ue_ul_table_final']=final
   except Exception as error:
    outcome['ue_ul_table_final']={'verified':False,'error':type(error).__name__+': '+str(error)}
  if '--ue-private-llr-capture' in a.radio_options:
   # Runs only after both-radio cleanup and UPF restoration attempts. Any
   # diagnostic failure is recorded, never allowed to bypass those operations.
   try:
    llr_result=persistent_run('ue',shlex.join(['sudo','-n','python3','/home/kong/fix_oran/hardware_migration_20261113/scripts/private_llr_runtime.py','--case',a.name,'--postflight']),20)
    outcome['private_llr_postflight']=llr_result
   except Exception as error:
    outcome['private_llr_postflight']={'error':type(error).__name__+': '+str(error)}
  if continuity_cases:
   # Five-second samplers finish when the owned radio exits.
   time.sleep(6)
   monitor_dir=Path('evidence')/(a.name+'-control');monitor_dir.mkdir(parents=True,exist_ok=True)
   for role,session in continuity_cases.items():
    user='yuzhuo' if role=='gnb' else 'kong'
    result=persistent_run(role,f'sudo -n cat /home/{user}/fix_oran/hardware_migration_20261113/private/{session}/continuity-memory-summary.json',15)
    try:
     assert result.get('exit')==0
     summary=json.loads(result['stdout'])
    except (AssertionError,KeyError,json.JSONDecodeError):
     summary={'error':'Continuity monitor summary unavailable','case':session,'role':role}
    (monitor_dir/(role+'-continuity-memory.json')).write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')

finally:
 out=Path('evidence')/(a.name+'-control');out.mkdir(exist_ok=True,parents=True)
 outcome['ended_unix']=time.time()
 (out/'outcome.json').write_bytes(json.dumps(outcome,indent=2).encode())
 (out/'connection-record.json').write_bytes(json.dumps({'mode':'pre-established-SSH-command-channel','commands':records},indent=2).encode())
 for client in clients.values():client.close()
