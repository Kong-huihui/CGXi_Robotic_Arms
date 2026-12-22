"""Route this one GitHub backup through this PC; no credentials leave the server."""
import socket, select, threading, subprocess, time
from remote_ops import connect
client=connect('gnb')
transport=client.get_transport()
port=transport.request_port_forward('127.0.0.1',0)
stop=threading.Event()
def relay(ch):
 sock=None
 try:
  header=b''
  while b'\r\n\r\n' not in header and len(header)<8192:
   b=ch.recv(1024)
   if not b: return
   header+=b
  if header.split(b'\r\n',1)[0] != b'CONNECT github.com:443 HTTP/1.1':
   ch.sendall(b'HTTP/1.1 403 Forbidden\r\n\r\n'); return
  sock=socket.create_connection(('github.com',443),timeout=15)
  sock.settimeout(None)
  ch.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
  while not stop.is_set():
   ready,_,_=select.select([ch,sock],[],[],1)
   for src in ready:
    data=src.recv(65536)
    if not data: return
    (sock if src is ch else ch).sendall(data)
 except (OSError,EOFError): pass
 finally:
  ch.close()
  if sock: sock.close()
def accept():
 while not stop.is_set():
  ch=transport.accept(1)
  if ch: threading.Thread(target=relay,args=(ch,),daemon=True).start()
threading.Thread(target=accept,daemon=True).start()
try:
 root='/home/yuzhuo/fix_oran/hardware_migration_20261113'
 git=f'git -C {root} -c http.proxy=http://127.0.0.1:{port}'
 _,out,err=client.exec_command(git+' push origin experiment/dpdkrf-migration-20261113 && '+git+' ls-remote origin refs/heads/experiment/dpdkrf-migration-20261113',timeout=90)
 print(out.read().decode(),err.read().decode())
 print('exit',out.channel.recv_exit_status())
finally:
 stop.set(); transport.cancel_port_forward('127.0.0.1',port); client.close()
