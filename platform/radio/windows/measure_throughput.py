"""Run an isolated, address-bound TCP test on an already attached 5G session."""
from pathlib import Path
import argparse,json,re,shlex,time
from remote_ops import run
p=argparse.ArgumentParser()
p.add_argument('name')
p.add_argument('--seconds',type=int,default=30)
p.add_argument('--direction',choices=['dl','ul'],default='dl')
p.add_argument('--streams',type=int,default=1)
a=p.parse_args()
assert re.fullmatch('[a-zA-Z0-9_-]+',a.name) and 1<=a.seconds<=1800 and 1<=a.streams<=8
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
server=f'{root}/evidence/{a.name}-server.json'
server_err=f'{root}/evidence/{a.name}-server.stderr'
port=55231
assert not checked('gnb',f'ss -H -ltn sport = :{port}').strip(),'Measurement port already in use'
checked('gnb',f'nohup timeout {a.seconds+25} iperf3 -s -1 -B 10.45.0.1 -p {port} -J > {server} 2> {server_err} < /dev/null & echo $!')
time.sleep(1)
command=f'iperf3 -c 10.45.0.1 -B {ueip} -p {port} -t {a.seconds} -P {a.streams} -J --get-server-output'+(' -R' if a.direction=='dl' else '')
started=time.time()
r=run('ue',command,a.seconds+20)
(out/'client.json').write_text(r.get('stdout',''),encoding='utf-8')
(out/'client.stderr').write_text(r.get('stderr',r.get('error','')),encoding='utf-8')
server_text=checked('gnb',f'cat {server}')
(out/'server.json').write_text(server_text,encoding='utf-8')
client=json.loads(r.get('stdout','{}'))
srv=json.loads(server_text)
receiver=client if a.direction=='dl' else srv
result={'name':a.name,'direction':a.direction,'streams':a.streams,'requested_seconds':a.seconds,
 'started_unix':started,'ue_ip':ueip,'ue_route':route,'gnb_route':route_gnb,'client_exit':r.get('exit'),
 'error':client.get('error',srv.get('error')),
 'receiver':receiver.get('end',{}).get('sum_received'),
 'sender':(srv if a.direction=='dl' else client).get('end',{}).get('sum_sent')}
if result['receiver']:
 result['receiver_mbps']=result['receiver']['bits_per_second']/1e6
 result['full_window']=result['receiver']['seconds']>=a.seconds-.5
 result['dl_target_pass']=a.direction=='dl' and result['receiver_mbps']>=200 and result['full_window'] and not result['error']
(out/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
print(json.dumps(result,ensure_ascii=False,indent=2))
