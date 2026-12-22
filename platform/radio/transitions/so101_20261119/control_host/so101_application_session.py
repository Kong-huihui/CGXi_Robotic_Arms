"""SO101 application workload for the existing identity-checked radio controller.

All remote commands use its pre-authenticated channels. No SSH login during RF.
Applications stop before this hook returns and the radio controller cleans up.
"""
import hashlib,json,shlex,time,re,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parent
APPS={'gnb':'/home/yuzhuo/fix_oran/so101_on_dpdkrf_20261119','ue':'/home/kong/so101/on_dpdkrf_20261119'}
RADIO={r:'/home/'+('yuzhuo' if r=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113' for r in APPS}

def run_application(run,case,spec_path,seconds):
 from so101_radio_profile import select
 spec=json.loads(Path(spec_path).read_text());profile=select(spec.get('radio_profile','baseline'));PROFILE_SHA=profile['sha256']
 assert spec['case']==case and spec['seconds']==seconds and spec['profile_sha256']==PROFILE_SHA
 expected=profile['expected'];out=ROOT/'so101_migration_20261119'/'evidence'/case;out.mkdir(parents=True,exist_ok=False)
 result={'case':case,'mode':spec['mode'],'requested_seconds':seconds,'requested_steps':spec.get('steps'),'selection':spec.get('selection'),'iperf':False,'radio_profile_sha256':PROFILE_SHA,'status':'failed','hosts':{},'execution_readiness':False}
 attempted=[];captures=[]
 def call(role,code,sudo=False,timeout=15):
  reply=run(role,('sudo -n ' if sudo else '')+'python3 -c '+shlex.quote(code),timeout)
  if reply.get('exit')!=0:raise RuntimeError(role+': '+reply.get('stderr','')[-1500:])
  return reply['stdout']
 def touch(role,name):call(role,'from pathlib import Path; Path('+repr(APPS[role]+'/runtime/'+case+'/'+name)+').touch()')
 def pulse():
  for role in attempted:touch(role,'lease')
  for role in captures:
   if get(role,case+'/capture-result.json') is not None:raise RuntimeError('Evidence capture exited early on '+role)
 def read(role,rel):
  return call(role,'from pathlib import Path; p=Path('+repr(APPS[role]+'/runtime/'+rel)+');print(p.read_text() if p.exists() else "null")')
 def get(role,rel):return json.loads(read(role,rel))
 try:
  # Compare complete selected manifest fields privately before any application is launched.
  for role in APPS:
   code='''import json,pathlib,hashlib,os,subprocess
root=pathlib.Path(ROOT);case=CASE;role=ROLE;expected=EXPECTED
work=root/'private'/case;m=json.loads((work/'manifest.json').read_text())
normalize=lambda x:x.replace('/private/'+case+'/', '/private/CASE/')
observed={'experiment_options':m['experiment_options'],'env':m['env'],'files':{normalize(p):h for p,h in m['files'].items()},'command':[normalize(x) for x in m['command']]}
assert observed==expected,'Selected radio manifest differs'
pid=int((work/'radio.pid').read_text());proc=pathlib.Path('/proc')/str(pid)
assert (proc/'cwd').resolve()==work
assert (proc/'cmdline').read_bytes().rstrip(b'\\0').split(b'\\0')==[x.encode() for x in m['command'][3:]]
exe=pathlib.Path(m['command'][3]);assert (proc/'exe').resolve()==exe
assert hashlib.sha256(exe.read_bytes()).hexdigest()==m['files'][str(exe)]
ident={'pid':pid,'start_ticks':int((proc/'stat').read_text().rsplit(')',1)[1].split()[19]),'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()}
iface='ogstun' if role=='gnb' else 'oaitun_ue1'
data=json.loads(subprocess.check_output(['ip','-j','-4','addr','show','dev',iface]))
ips=[x['local'] for a in data for x in a['addr_info'] if x['family']=='inet'];assert len(ips)==1
print(json.dumps({'radio_identity':ident,'interface':iface,'ip':ips[0],'manifest_verified':True,'exe_sha256':m['files'][str(exe)]}))
'''.replace('ROOT',repr(RADIO[role])).replace('CASE',repr(case)).replace('ROLE',repr(role)).replace('EXPECTED',repr(expected[role]))
   # Restore the normalization placeholder altered by token replacement.
   code=code.replace("'/private/"+repr(case)+"/'", "'/private/CASE/'")
   result['hosts'][role]=json.loads(call(role,code,True,25))
  for role in APPS:
   other='ue' if role=='gnb' else 'gnb';host=result['hosts'][role];peer=result['hosts'][other]['ip']
   host['peer']=peer
   route=json.loads(call(role,"import subprocess,json;print(subprocess.check_output("+repr(['ip','-j','route','get',peer,'from',host['ip']])+",text=True))"))[0]
   assert route.get('dev')==host['interface'],'User-plane route mismatch'
   assert host['ip'].startswith('10.45.') and peer.startswith('10.45.'),'Unexpected user-plane network'
   host['route']=route
   app_spec=dict(spec,role=role,interface=host['interface'],peer=peer,radio_identity=host['radio_identity'],management_interface='enp4s0' if role=='gnb' else 'enp5s0')
   if spec['mode']=='execute':
    age=time.time()-spec['onsite_confirmed_unix'];assert 0<=age<150,'On-site confirmation expired; no execute launch'
    # Hosts have measured wall-clock offsets. Translate age, never compare raw cross-host epochs.
    remote_now=float(call(role,'import time;print(time.time())'))
    app_spec['onsite_confirmed_unix']=remote_now-age
   code="from pathlib import Path;import json;p=Path("+repr(APPS[role]+'/runtime/'+case)+");p.mkdir(parents=True,exist_ok=False);(p/'session-spec.json').write_text("+repr(json.dumps(app_spec))+" );(p/'lease').touch()"
   call(role,code)
   # Capture is bounded and stops by a case-local marker even if app launch fails.
   cmd=f'nohup sudo -n python3 {APPS[role]}/scripts/capture_session.py {case} --seconds {seconds+200} > {APPS[role]}/runtime/{case}/capture-launch.log 2>&1 < /dev/null &'
   assert run(role,cmd,10).get('exit')==0;captures.append(role)
   observer=f'nohup sudo -n python3 {APPS[role]}/scripts/radio_observer.py {case} --seconds {seconds+200} > {APPS[role]}/runtime/{case}/radio-observer-launch.log 2>&1 < /dev/null &'
   assert run(role,observer,10).get('exit')==0
  for role in APPS:
   deadline=time.monotonic()+5
   while get(role,case+'/capture-ready.json') is None:
    if get(role,case+'/capture-result.json') is not None:raise RuntimeError('Capture startup failed on '+role)
    if time.monotonic()>deadline:raise RuntimeError('Capture failed on '+role)
    time.sleep(.2)
  # gNB first: full local checkpoint warmup before UE publishes observations.
  for role in APPS:
   attempted.append(role);touch(role,'lease')
   cmd=f'nohup python3 {APPS[role]}/scripts/session_process.py run {case} > {APPS[role]}/runtime/{case}/owner-launch.log 2>&1 < /dev/null &'
   assert run(role,cmd,10).get('exit')==0
   if role=='gnb':
    deadline=time.monotonic()+100
    while get(role,case+'-app/model_ready.json') is None:
     pulse()
     failure=get(role,case+'/session-result.json')
     if failure is not None:raise RuntimeError('gNB startup failed: '+json.dumps(failure))
     if time.monotonic()>deadline:raise TimeoutError('Local model warmup timeout')
     time.sleep(1)
    ready=get(role,case+'-app/model_ready.json')
    assert ready['model_id']==spec['selection']['model_id'],'Loaded gNB checkpoint differs; UE will not launch'
  deadline=time.monotonic()+seconds+60;next_progress=0
  while True:
   pulse()
   ue_result=get('ue',case+'/session-result.json')
   if ue_result is not None:
    result['ue_session']=ue_result
    summary=get('ue',case+'-app/controller/summary.json');result['controller']=summary
    if summary is None or summary.get('status')!='complete' or ue_result.get('exit')!=0:raise RuntimeError('UE application failed; inspect preserved evidence')
    if spec['mode']!='execute':assert summary['motor_commands_sent']==0
    if spec.get('steps') is not None:assert summary['completed_steps']==spec['steps'],'Controller ended before requested step count'
    result['status']='complete';break
   if get('gnb',case+'/session-result.json') is not None:raise RuntimeError('gNB application exited')
   if time.monotonic()>deadline:raise TimeoutError('Application completion deadline exceeded')
   if time.monotonic()>next_progress:
    print('SO101_PROGRESS '+json.dumps(get('ue',case+'-app/controller/progress.json')),flush=True);next_progress=time.monotonic()+15
   time.sleep(2)
 except BaseException as error:
  result['error']=type(error).__name__+': '+str(error);raise
 finally:
  # Never return to the radio cleanup until application stop has been attempted.
  result['cleanup']={}
  for role in reversed(attempted):
   try:
    reply=run(role,f'python3 {APPS[role]}/scripts/session_process.py stop {case}',15);assert reply.get('exit')==0
    deadline=time.monotonic()+12
    while get(role,case+'/session-result.json') is None:
     if time.monotonic()>deadline:raise RuntimeError('Application owner did not finish cleanup')
     time.sleep(.25)
    result['cleanup'][role]='stopped'
   except Exception as error:result['cleanup'][role]='ERROR '+str(error)
  for role in captures:
   try:touch(role,'CAPTURE_STOP')
   except Exception as error:result['cleanup'][role+'_capture']='ERROR '+str(error)
  for role in captures:
   try:
    deadline=time.monotonic()+7
    while get(role,case+'/capture-result.json') is None:
     if time.monotonic()>deadline:raise RuntimeError('Capture did not finalize')
     time.sleep(.3)
    code="import sys,json;sys.path.insert(0,"+repr(APPS[role]+'/scripts')+");from audit_capture import inspect;print(json.dumps([inspect(p) for p in "+repr([APPS[role]+'/runtime/'+case+'/'+n+'.pcap' for n in ['userplane','management']])+ "]))"
    result.setdefault('capture_audit',{})[role]=json.loads(call(role,code,True))
   except Exception as error:result['cleanup'][role+'_capture']='ERROR '+str(error)
  for role in captures:
   for rel in ['session-result.json','owner.json','capture-ready.json','capture-result.json','userplane-capture.log','management-capture.log','supervised.log','owner-launch.log','capture-launch.log','radio-observer.jsonl','radio-observer-result.json','radio-observer-launch.log','radio-guard.json','radio-guard-trip.json']:
    try:(out/(role+'-'+rel)).write_text(read(role,case+'/'+rel),encoding='utf-8')
    except Exception:pass
   for rel in ['controller/summary.json','controller/responses.json','controller/attempts.json','controller/control.jsonl','controller/arguments.json','model_ready.json','inference.jsonl','dds/events.jsonl','dds/route.json','controller.log','dds.log','model.log']:
    try:(out/(role+'-'+rel.replace('/','-'))).write_text(read(role,case+'-app/'+rel),encoding='utf-8')
    except Exception:pass
  if result['status']=='complete':
   try:
    assert result['cleanup']=={'ue':'stopped','gnb':'stopped'},'Incomplete owned cleanup'
    heads={role:json.loads((out/(role+'-owner.json')).read_text())['app_head'] for role in APPS}
    assert heads['gnb']==heads['ue'],'Two application checkouts differ'
    result['application_git']=heads
    result['runtime_launcher_sha256']={role:json.loads((out/(role+'-owner.json')).read_text())['launcher_sha256'] for role in APPS}
    for role in APPS:
     user,mgmt=result['capture_audit'][role]
     assert user['counts']['tcp_packets']>0 and len(user['directions'])==2
     assert mgmt['counts']['packets']==0,'Application-port traffic observed on management interface'
     for plane in ['userplane','management']:
      text=(out/(role+'-'+plane+'-capture.log')).read_text()
      drops=re.findall(r'(\d+) packets dropped by kernel',text);assert drops==['0'],'Capture dropped packets or lacks final statistics'
    responses=json.loads((out/'ue-controller-responses.json').read_text())
    attempts=json.loads((out/'ue-controller-attempts.json').read_text())
    assert attempts and len(attempts)==len(responses)==result['controller']['requests']
    assert all(x.get('accepted') is True for x in attempts)
    times=sorted(x['e2e_ms'] for x in responses);assert max(times)<=500
    result['response_statistics']={'count':len(times),'mean_ms':statistics.mean(times),'p95_nearest_rank_ms':times[max(0,__import__('math').ceil(len(times)*.95)-1)],'max_ms':max(times),'failed_requests':0}
    controls=[json.loads(l) for l in (out/'ue-controller-control.jsonl').read_text().splitlines() if l.strip()]
    gaps=[(b['monotonic_ns']-a['monotonic_ns'])/1e6 for a,b in zip(controls,controls[1:])]
    result['max_output_gap_ms']=max(gaps) if gaps else None
    photo_code="import json,cv2;from pathlib import Path;root=Path("+repr(APPS['gnb']+'/runtime/'+case+'-app')+");d={};\nfor n in ['fixed','handeye']:\n x=cv2.imread(str(root/(n+'.jpg')));assert x is not None;d[n]={'mean_luma':float(cv2.cvtColor(x,cv2.COLOR_BGR2GRAY).mean()),'std_luma':float(cv2.cvtColor(x,cv2.COLOR_BGR2GRAY).std())}\nprint(json.dumps(d))"
    photo_cmd=['taskset','-c','0,1',APPS['gnb']+'/.venv/bin/python','-c',photo_code]
    result['received_image_luminance']=json.loads(call('gnb','import subprocess;print(subprocess.check_output('+repr(photo_cmd)+',text=True))'))
    visible=all(x['mean_luma']>=5 and x['std_luma']>=2 for x in result['received_image_luminance'].values())
    result['image_visibility_sanity_passed']=visible
    result['execution_readiness']=bool(spec['mode']=='shadow' and result['controller']['elapsed_seconds']>=30 and gaps and max(gaps)<=250 and visible)
    result['readiness_scope']='Shadow timing and non-black image sanity only; operator must verify scene and reset before motion. Not grasp success.'
    result['user_plane_and_deadline_verified']=True
   except (AssertionError,KeyError,OSError,ValueError) as error:
    result['status']='failed';result['acceptance_error']=str(error);result['user_plane_and_deadline_verified']=False
  result['ended_unix']=time.time()
  (out/'application-result.json').write_text(json.dumps(result,indent=2)+'\n')
 if result['status']!='complete':raise RuntimeError(result.get('acceptance_error','Application failed'))
 return result
