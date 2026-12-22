"""Run an isolated, address-bound test on an attached 5G session; TCP is acceptance."""
from pathlib import Path
import argparse,json,re,shlex,time
from remote_ops import run
p=argparse.ArgumentParser()
p.add_argument('name')
p.add_argument('--seconds',type=int,default=30)
p.add_argument('--direction',choices=['dl','ul'],default='dl')
p.add_argument('--streams',type=int,default=1)
p.add_argument('--radio-session',help='Optional owned radio session for per-socket GTP counter snapshots')
p.add_argument('--gnb-radio-session',help='Explicit restarted gNB case during recovery verification; UE case remains unchanged')
p.add_argument('--target-mbps',type=int,default=100)
p.add_argument('--congestion',choices=['cubic','bbr'],default='cubic')
p.add_argument('--udp-mbps',type=int,default=0,help='Optional UDP diagnostic offered rate; does not pass TCP acceptance')
p.add_argument('--tcp-mbps',type=int,default=0,help='Application-paced TCP offered load; not unlimited capacity acceptance')
a=p.parse_args()
assert re.fullmatch('[a-zA-Z0-9_-]+',a.name) and 1<=a.seconds<=3600 and 1<=a.streams<=8
if a.radio_session: assert re.fullmatch('[A-Za-z0-9_-]+',a.radio_session)
if a.gnb_radio_session: assert a.radio_session and re.fullmatch('[A-Za-z0-9_-]+',a.gnb_radio_session)
assert 0<=a.udp_mbps<=300 and (not a.udp_mbps or a.streams==1)
assert 0<=a.tcp_mbps<=300 and (not a.tcp_mbps or (not a.udp_mbps and a.streams==1))
out=Path('evidence')/a.name;out.mkdir(parents=True,exist_ok=False)
def checked(host,command,timeout=30):
 r=run(host,command,timeout)
 if r.get('exit')!=0: raise RuntimeError(str(r))
 return r['stdout']
ipdata=json.loads(checked('ue','ip -j -4 addr show oaitun_ue1'))
ueip=next(x['local'] for dev in ipdata for x in dev['addr_info'] if x['family']=='inet')
assert ueip.startswith('10.45.')
route=json.loads(checked('ue',f'ip -j route get 10.45.0.1 from {ueip}'))
assert route[0]['dev']=='oaitun_ue1',route
route_gnb=json.loads(checked('gnb',f'ip -j route get {ueip} from 10.45.0.1'))
assert route_gnb[0]['dev']=='ogstun',route_gnb
root='/home/yuzhuo/fix_oran/hardware_migration_20261113'
def transport_snapshot(previous=None):
 records={}
 for role,user in [('gnb','yuzhuo'),('ue','kong')]:
  rr=run(role,f'sudo -n python3 /home/{user}/fix_oran/hardware_migration_20261113/scripts/dpdk_telemetry.py {role}',10)
  try:
   records[role]=json.loads(rr.get('stdout','')) if rr.get('exit')==0 else {'error':'telemetry command failed'}
  except json.JSONDecodeError:
   records[role]={'error':'telemetry returned no complete JSON'}
 if a.radio_session:
  rr=run('gnb',f'sudo -n python3 {root}/scripts/gtp_socket_snapshot.py {a.gnb_radio_session or a.radio_session}',15)
  try: records['gtp_udp']=json.loads(rr.get('stdout',''))
  except json.JSONDecodeError: records['gtp_udp']={'status':'failed','error':rr.get('error') or rr.get('stderr') or 'No JSON'}
  records['radio_threads']={}
  for role,user in [('gnb','yuzhuo'),('ue','kong')]:
   session=(a.gnb_radio_session or a.radio_session) if role=='gnb' else a.radio_session
   command=f'sudo -n python3 /home/{user}/fix_oran/hardware_migration_20261113/scripts/owned_thread_snapshot.py {role} {session}'
   prior=(previous or {}).get('radio_threads',{}).get(role,{})
   if type(prior.get('process_start_ticks')) is int:
    command+=' --expected-start-ticks '+str(prior['process_start_ticks'])
   rr=run(role,command,15)
   try:
    records['radio_threads'][role]=json.loads(rr.get('stdout','')) if rr.get('exit')==0 else {'status':'failed','error':rr.get('error') or rr.get('stderr') or 'Thread snapshot failed'}
   except json.JSONDecodeError:
    records['radio_threads'][role]={'status':'failed','error':'Thread snapshot returned no complete JSON'}
 return records
transport_before=transport_snapshot()
server=f'{root}/evidence/{a.name}-server.json'
server_err=f'{root}/evidence/{a.name}-server.stderr'
port=55231
assert not checked('gnb',f'ss -H -ltn sport = :{port}').strip(),'Measurement port already in use'
checked('gnb',f'nohup timeout {a.seconds+25} iperf3 -s -1 -B 10.45.0.1 -p {port} -J > {server} 2> {server_err} < /dev/null & echo $!')
time.sleep(1)
command=f'timeout -s INT {a.seconds+15} iperf3 -c 10.45.0.1 -B {ueip} -p {port} -t {a.seconds} -P {a.streams} -J --get-server-output'+(' -R' if a.direction=='dl' else '')
if not a.udp_mbps: command+=' -C '+a.congestion
if a.udp_mbps: command+=f' -u -b {a.udp_mbps}M -l 1200'
if a.tcp_mbps: command+=f' -b {a.tcp_mbps}M'
started=time.time()
r=run('ue',command,a.seconds+20)
transport_after=transport_snapshot(transport_before)
(out/'client.json').write_text(r.get('stdout',''),encoding='utf-8')
(out/'client.stderr').write_text(r.get('stderr',r.get('error','')),encoding='utf-8')
server_result=run('gnb',f'cat {server}',15)
server_text=server_result.get('stdout','')
(out/'server.json').write_text(server_text,encoding='utf-8')
def parse_result(text,label):
 try: return json.loads(text)
 except json.JSONDecodeError: return {'error':label+' returned no complete JSON'}
client=parse_result(r.get('stdout',''),'client')
srv=parse_result(server_text,'server')
server_source='server_stdout_file'
if srv.get('error')=='server returned no complete JSON' and isinstance(client.get('server_output_json'),dict):
 embedded=client['server_output_json']
 if embedded.get('end',{}).get('sum_sent') and not embedded.get('error'):
  srv=embedded
  server_source='iperf_get_server_output_from_client'
  (out/'server-via-client.json').write_text(json.dumps(srv,indent=2)+'\n',encoding='utf-8')
receiver=client if a.direction=='dl' else srv
result={'name':a.name,'direction':a.direction,'streams':a.streams,'requested_seconds':a.seconds,
 'started_unix':started,'ue_ip':ueip,'ue_route':route,'gnb_route':route_gnb,'client_exit':r.get('exit'),
 'error':r.get('error') or client.get('error') or srv.get('error') or (None if r.get('exit')==0 else 'Client exited unsuccessfully'),
 'receiver':receiver.get('end',{}).get('sum_received'),
 'sender':(srv if a.direction=='dl' else client).get('end',{}).get('sum_sent')}
result['server_source']=server_source
result['transport_before']=transport_before
result['transport_after']=transport_after
result['protocol']='UDP' if a.udp_mbps else 'TCP'
result['target_mbps']=a.target_mbps
result['congestion']=a.congestion if not a.udp_mbps else None
if a.tcp_mbps:
 result['application_paced_tcp_mbps']=a.tcp_mbps
 result['measurement_scope']='Offered-load service test, not an unlimited TCP capacity test'
if a.udp_mbps:
 result['offered_mbps']=a.udp_mbps
 from iperf_udp_receiver import select_receiver
 result['receiver'],result['udp_receiver_counter_audit']=select_receiver(client,srv,a.direction)
 result['sender']=(srv if a.direction=='dl' else client).get('end',{}).get('sum_sent') or (srv if a.direction=='dl' else client).get('end',{}).get('sum')
if result['receiver']:
 result['receiver_mbps']=result['receiver']['bits_per_second']/1e6
 result['full_window']=a.seconds-.5<=result['receiver']['seconds']<=a.seconds+2 and not result['error']
 result['dl_target_pass']=not a.udp_mbps and not a.tcp_mbps and a.direction=='dl' and result['receiver_mbps']>a.target_mbps and result['full_window'] and not result['error']
(out/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if not k.startswith('transport_')},ensure_ascii=False,indent=2))
