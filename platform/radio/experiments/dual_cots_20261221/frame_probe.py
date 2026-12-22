#!/usr/bin/env python3
"""Two synthetic camera streams with an ACK after each complete frame; no camera or personal data."""
import math,os,selectors,socket,statistics,struct,sys,time,json
now=time.monotonic
def receive(upf,port,secs,size,fps,ips):
    streams={};buffers={};seen={};bins={}
    server=socket.socket()
    server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    server.bind((upf,port));server.listen(2);server.settimeout(18)
    selector=selectors.DefaultSelector()
    for _ in ips:
        c,(peer,_)=server.accept()
        if peer not in ips or peer in streams:raise ValueError("Unexpected peer")
        c.settimeout(3);c.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        streams[peer]=c;buffers[peer]=bytearray();seen[peer]=-1;bins[peer]=[0]*secs
        selector.register(c,selectors.EVENT_READ,peer)
    server.close()
    for c in streams.values():c.sendall(b'G')
    start=now()+2;end=start+secs
    while now()<end+3 and selector.get_map():
        for key,_ in selector.select(.05):
            peer=key.data;c=key.fileobj
            chunk=c.recv(65536)
            if not chunk:
                selector.unregister(c);continue
            v=buffers[peer];v.extend(chunk)
            if len(v)<size+4:continue
            assert len(v)==size+4
            seq=struct.unpack('!I',v[:4])[0]
            assert seq>seen[peer]
            seen[peer]=seq;v.clear()
            j=math.floor(now()-start)
            if 0<=j<secs:bins[peer][j]+=1
            c.sendall(struct.pack('!I',seq))
    print(json.dumps([bins[k] for k in ips]))
def send(upf,port,secs,size,fps,src):
    c=socket.socket();c.bind((src,0));c.settimeout(18)
    c.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
    c.connect((upf,port));assert c.recv(1)==b'G'
    c.settimeout(4)
    t=now();payload=os.urandom(size);i=0;times=[];miss=0
    while i<(secs+2.5)*fps:
        time.sleep(max(0,t+i/fps-now()))
        j=math.floor((now()-t)*fps)
        if j>i:i=j
        if i>=(secs+2.5)*fps:break
        stamp=struct.pack('!I',i);tx=now()
        c.sendall(stamp+payload)
        ack=c.recv(4,socket.MSG_WAITALL)
        while len(ack)<4:
            extra=c.recv(4-len(ack))
            if not extra:raise EOFError('partial ACK')
            ack+=extra
        assert ack==stamp
        latency=(now()-tx)*1000
        if 2*fps<=i<(secs+2)*fps:
            times.append(round(latency,3));miss+=int(latency>1000/fps)
        i+=1
    c.close()
    print(json.dumps(dict(ack_count=len(times),skipped=secs*fps-len(times),over_period=miss,avg_ms=round(statistics.mean(times),3),p95_ms=sorted(times)[math.ceil(.95*len(times))-1],max_ms=max(times),ms=times)))
if __name__=='__main__':
    role,upf=sys.argv[1:3]
    port,secs,size,fps=map(int,sys.argv[3:7])
    assert upf in ('10.45.0.1','127.0.0.1') and 5000<port<5600 and 1<=secs<=180 and 0<size<=1000000 and 1<=fps<=30
    if role=='rx':receive(upf,port,secs,size,fps,sys.argv[7:])
    if role=='tx':send(upf,port,secs,size,fps,sys.argv[7])
