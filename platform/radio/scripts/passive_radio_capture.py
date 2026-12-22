"""Five-second receive-only kernel socket sample, no DPDK or RF commands."""
from pathlib import Path
import socket, struct, time, json, os
assert os.geteuid()==0
r=Path(__file__).resolve().parents[1]
for p in Path('/proc').glob('[0-9]*'):
 try:
  if (p/'exe').resolve().name in ('nr-softmodem','nr-uesoftmodem','build-driver-probe','build-rf-restart-probe'):
   raise RuntimeError('Stop active RF first')
 except (FileNotFoundError,PermissionError): pass
s=socket.socket(socket.AF_PACKET,socket.SOCK_RAW,socket.htons(3))
s.bind(('enp5s0f0np0',0))
s.setsockopt(263,1,struct.pack('IHH8s',socket.if_nametoindex('enp5s0f0np0'),1,0,b''))
s.settimeout(.25)
record={'duration_seconds':5,'receive_only':True,'count':0,'types':{},'first':None,'last':None,'bad_headers':[]}
deadline=time.monotonic()+5
while time.monotonic()<deadline:
 try: data,addr=s.recvfrom(128)
 except socket.timeout: continue
 if len(data)<64 or addr[2]==socket.PACKET_OUTGOING: continue
 h=struct.unpack_from('<8Q',data)
 t=h[7]&0xffffffff
 record['count']+=1
 k=f'{t:08x}';record['types'][k]=record['types'].get(k,0)+1
 if t==0x11111111:
  if record['first'] is None: record['first']=h[5]
  record['last']=h[5]
 elif len(record['bad_headers'])<12: record['bad_headers'].append([f'{v:x}' for v in h])
s.close()
(r/'evidence/passive39.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps(record,indent=2))
