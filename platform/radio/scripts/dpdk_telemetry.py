import socket,json,sys
role=sys.argv[1]
s=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
s.settimeout(3)
s.connect('/var/run/dpdk/own-'+role+'/dpdk_telemetry.v2')
result={'greeting':json.loads(s.recv(65536))}
def query(q):
 s.send(q.encode()); return json.loads(s.recv(65536))
ports=query('/ethdev/list')['/ethdev/list']
result['ports']={}
for p in ports:
 result['ports'][p]={key:query('/ethdev/'+key+','+str(p)) for key in ('link_status','stats')}
 result['ports'][p]['xstats']=query('/ethdev/xstats,'+str(p))
s.close()
print(json.dumps(result,indent=2))
