from pathlib import Path
import json,subprocess,time,os,re

def run(args):
 try:
  p=subprocess.run(args,capture_output=True,text=True,timeout=5)
  return {'code':p.returncode,'stdout':p.stdout[:200000],'stderr':p.stderr[:500]}
 except Exception as e:return {'error':type(e).__name__}
def text(p):
 try:return Path(p).read_text().strip()
 except OSError:return None
active=[]
for p in Path('/proc').iterdir():
 if not p.name.isdigit():continue
 c=text(p/'comm') or ''
 if c in ('nr-softmodem','nr-uesoftmodem'):
  active.append({'pid':int(p.name),'comm':c,'exe':os.readlink(p/'exe')})
if active:print(json.dumps({'status':'refused_active_radio','active':active}));raise SystemExit(2)
report={'schema':1,'status':'read_only_RF_off','sample_unix':time.time(),'active_radio':active,'tc':{},'rps':{},'firewall_rate_rules':{},'cpu_quotas':[]}
interfaces=sorted(p.name for p in Path('/sys/class/net').iterdir())
for iface in interfaces:
 rows={}
 for kind,scope in [('qdisc',None),('class',None),('filter','root'),('filter','ingress'),('filter','egress')]:
  argv=['tc','-j','-s',kind,'show','dev',iface]+([scope]if scope else[]);r=run(argv)
  if r.get('code')==0:
   try:rows[kind+'_'+str(scope)]=json.loads(r['stdout'])
   except ValueError:rows[kind+'_'+str(scope)]={'parse_error':True}
  else:rows[kind+'_'+str(scope)]={'code':r.get('code'),'error':r.get('error',r.get('stderr'))}
 report['tc'][iface]=rows
 report['rps'][iface]={str(p.relative_to(Path('/sys/class/net')/iface)):text(p)for p in (Path('/sys/class/net')/iface/'queues').glob('rx-*/*')if p.name in('rps_cpus','rps_flow_cnt')}
for key,args in [('iptables',['iptables-save']),('ip6tables',['ip6tables-save']),('nft',['nft','-j','list','ruleset'])]:
 r=run(args);s=r.get('stdout',''); matches=[]
 for line in s.splitlines():
  if re.search(r'(?i)(\blimit\b|hashlimit|police|\brate\b|quota)',line):
   # retain type/numeric rate only; no addresses or arbitrary rule strings
   matches.append({'keywords':re.findall(r'(?i)\b(?:hashlimit|limit|police|rate|quota|burst|drop|accept)\b',line),'rate_tokens':re.findall(r'\b\d+(?:\.\d+)?\s*(?:[kmg]?bit|[kmg]?bps|/second|/minute|/hour|bytes|packets)',line,re.I)})
 report['firewall_rate_rules'][key]={'exit':r.get('code'),'error':r.get('error',r.get('stderr')),'matching_rules':matches,'total_bytes_read':len(s)}
for p in Path('/sys/fs/cgroup').rglob('cpu.max'):
 if len(report['cpu_quotas'])>=256:report['quota_truncated']=True;break
 value=text(p)
 if value and not value.startswith('max '):report['cpu_quotas'].append({'path':str(p.parent),'cpu_max':value,'cpu_stat':text(p.parent/'cpu.stat')})
report['cgroup_root']={k:text(Path('/sys/fs/cgroup')/k)for k in ('cpu.max','cpuset.cpus.effective','cpu.stat')}
report['known_previous_UE_cgroup']='Previous radio process is gone; its exact cgroup cannot be proven from absent /proc identity.'
def softnet():
 rows=[]
 for i,l in enumerate(Path('/proc/net/softnet_stat').read_text().splitlines()):
  a=l.split();rows.append({'cpu':i,'processed':int(a[0],16),'dropped':int(a[1],16),'time_squeeze':int(a[2],16)})
 return {'unix':time.time(),'rows':rows}
report['softnet_before']=softnet();time.sleep(1);report['softnet_after']=softnet()
report['net_core']={k:text('/proc/sys/net/core/'+k)for k in ('netdev_max_backlog','netdev_budget','netdev_budget_usecs','rps_sock_flow_entries')}
report['scope']='RF-off counters; cannot infer loaded-run backlog from idle snapshots. No writes/signals/network payloads.'
print(json.dumps(report))
