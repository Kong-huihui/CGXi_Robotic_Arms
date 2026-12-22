import sys,subprocess,shlex,time,concurrent.futures as cf, json, math, pathlib,re
from pathlib import Path
def run(c,cmd,t=15):
 i,o,e=c.exec_command("export LC_ALL=C; "+cmd,timeout=t)
 i.channel.shutdown_write()
 a=o.read().decode(errors="replace");b=e.read().decode(errors="replace")
 if o.channel.recv_exit_status():raise RuntimeError((a+b)[-270:])
 return a.strip()
def addr(c,ip,dev):
 assert re.fullmatch("10[.]45[.]0[.]\\d{1,3}",ip) and re.fullmatch("[a-z0-9_-]{3,20}",dev)
 r=run(c,"ip -4 route get 10.45.0.1")
 if f"dev {dev} src {ip} " not in r: raise RuntimeError("UPF route mismatch")
 if f"dev {dev} " not in run(c,"ip -4 route get 10.45.0.1 from "+ip):raise RuntimeError("source-specific UPF route mismatch")
def net(c,dev):
 return [int(x) for x in run(c,'cd /sys/class/net/'+dev+'/statistics && cat tx_bytes rx_bytes tx_dropped rx_dropped tx_errors rx_errors').splitlines()]
def paired(g,peers,folder,tag,secs=20,targets=(0,0),port=5320,sndbuf=None):
 sndbuf=sndbuf or [0]*len(peers)
 assert len(sndbuf)==len(peers) and all(type(x)==int for x in sndbuf)
 upf='10.45.0.1';src=(folder/'paired_upload.py').read_text('utf8')
 pf=folder/(tag+'.json');assert not pf.exists()
 names=list(peers);assert len(targets)==len(names) and (all(targets) or not any(targets))
 ips=[peers[x][1] for x in names];assert len(ips)==len(set(ips))
 for c,ip,dev in peers.values():addr(c,ip,dev)
 cmd='timeout '+str(secs+35)+' python3 -c '+shlex.quote(src)
 def snapshot():
  return {name:net(c,dev) for name,(c,ip,dev) in peers.items()}|{'UPF':net(g,'ogstun')}
 pre=snapshot()
 started=run(g,'date -Is')
 rec=dict(tag=tag,start=started,protocol='UDP' if all(targets) else 'TCP',duration=secs)
 with cf.ThreadPoolExecutor(4) as ex:
  sv=ex.submit(run,g,cmd+f' rx {upf} {port} {secs} {int(bool(targets[0]))} '+' '.join(ips),secs+40)
  time.sleep(.55)
  if sv.done():raise RuntimeError(sv.result())
  clients=[ex.submit(run,peers[n][0],cmd+f' tx {upf} {port} {secs} {ips[i]} {i} {targets[i]} {sndbuf[i]}',secs+40) for i,n in enumerate(names)]
  try:
   r=json.loads(sv.result())
   rec.update(total=r['total_Mbps'],window_start_epoch=r['window_start_epoch'])
   for i,n in enumerate(names):
    tx=json.loads(clients[i].result());rx=r['rx'][str(i)]
    rec[n]=dict(**tx,**rx,target=targets[i])
    if targets[i]:
     rec[n]['loss_pct']=round(100*(1-rx['recv']/tx['sent']),4)
     rec[n]['actual_tx_mbps']=round(tx['sent']*9600/tx['send_seconds']/1e6,3)
  except Exception as e:
   rec['failure']=str(e)[:240]
 try:
  post=snapshot();rec['counters']={k:[y-x for y,x in zip(post[k],pre[k])] for k in pre}
  for c,ip,dev in peers.values():addr(c,ip,dev)
  if 'failure' not in rec:
   rec['paths_verified']=all(rec['counters'][n][0]>=sum(rec[n]['bytes']) for n in names) and rec['counters']['UPF'][1]>=sum(sum(rec[n]['bytes']) for n in names)
 except Exception as e:
  rec.update(paths_verified=False,post_error=str(e)[:160])
 if len(names)==2 and 'failure' not in rec:
  rec['both_nonempty_s']=sum(bool(x and y) for x,y in zip(*(rec[n]['bytes'] for n in names)))
 with pf.open('x',encoding='utf8',newline='\n') as f:json.dump(rec,f,indent=2)
 print(tag,rec.get('failure','OK'),round(rec.get('total',0),3),rec.get('both_nonempty_s'),rec.get('paths_verified'), {n:{k:round(z,3) if type(z)==float else z for k,z in rec.get(n,{}).items() if k in ('Mbps','rtt_avg','rtt_p95','rtt_max','ping_sent','ping_recv','loss_pct','actual_tx_mbps')} for n in names},flush=True)
 return rec
