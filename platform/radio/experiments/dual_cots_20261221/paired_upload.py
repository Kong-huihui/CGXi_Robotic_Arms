#!/usr/bin/env python3
"""Synchronized receive windows on one UPF. Use with private test endpoints only."""
import json,socket as so,time,sys,selectors,statistics,math,subprocess,re,os,struct,tempfile
now=time.monotonic
def run_rx(ip,p,addrs,secs,udp):
    assert len(addrs)==len(set(addrs)) and 1<=len(addrs)<=2
    cs={};data={};idx=selectors.DefaultSelector()
    with so.socket() as srv:
        srv.setsockopt(so.SOL_SOCKET,so.SO_REUSEADDR,1);srv.bind((ip,p));srv.listen(4);srv.settimeout(14)
        for _ in addrs:
            c,(peer,_)=srv.accept()
            if peer not in addrs or peer in cs:raise RuntimeError("unexpected peer")
            cs[peer]=c
    counts={};seq={};repeated={};bad={};stats={}
    for i,peer in enumerate(addrs):
        if udp:
            s=so.socket(type=so.SOCK_DGRAM);s.setsockopt(so.SOL_SOCKET,so.SO_RCVBUF,4<<20)
            s.bind((ip,p+i+1))
        else:s=cs[peer]
        s.setblocking(False);idx.register(s,selectors.EVENT_READ,peer);data[peer]=s
        counts[peer]=[0]*secs;seq[peer]=set();repeated[peer]=0;bad[peer]=0
    for c in cs.values():c.sendall(b'G')
    t=now();start=t+2;end=start+secs
    while now()<end+1:
        for k,_ in idx.select(.04):
            peer=k.data
            try:
                if udp:
                    msg,src=k.fileobj.recvfrom(1600)
                    if src[0]!=peer or len(msg)!=1200:bad[peer]+=1;continue
                    n=struct.unpack('!I',msg[:4])[0]
                    if n in seq[peer]:repeated[peer]+=1;continue
                    seq[peer].add(n)
                else:
                    msg=k.fileobj.recv(131072)
                    if not msg:
                        idx.unregister(k.fileobj)
                        if now()<end-.05:raise RuntimeError("early EOF")
                        continue
            except BlockingIOError:continue
            j=int(math.floor(now()-start))
            if 0<=j<secs:counts[peer][j]+=len(msg)
    for i,peer in enumerate(addrs):
        v=counts[peer];stats[str(i)]=dict(bytes=v,Mbps=sum(v)*8e-6/secs,nonempty=sum(bool(x) for x in v))
        if udp:stats[str(i)].update(recv=len(seq[peer]),dup=repeated[peer],invalid=bad[peer])
    print(json.dumps({'seconds':secs,'rx':stats,'total_Mbps':sum(z['Mbps'] for z in stats.values()),'window_start_epoch':round(time.time()+start-now(),3)}),flush=True)
def run_tx(ip,p,src,i,secs,rate,sndbuf=0):
    c=so.socket();c.settimeout(18);c.bind((src,0))
    if sndbuf:
        assert not rate and 4096<=sndbuf<=1048576
        c.setsockopt(so.SOL_SOCKET,so.SO_SNDBUF,sndbuf)
    c.connect((ip,p))
    assert c.recv(1)==b'G'
    t=now();deadline=t+secs+2.5
    log=tempfile.TemporaryFile(mode="w+t")
    ping=subprocess.Popen(['ping','-n','-I',src,'-c',str(int((secs+2.3)/.21)),'-i','0.21','-W','2','-w',str(secs+4),ip],stdout=log,stderr=subprocess.DEVNULL,text=True,env={**os.environ,'LC_ALL':'C'})
    if rate:
        s=so.socket(type=so.SOCK_DGRAM);s.bind((src,0));s.connect((ip,p+1+i))
        dt=9600/(rate*1e6);n=0;payload=os.urandom(1196)
        while now()<deadline:
            pause=t+n*dt-now()
            if pause>.00008:time.sleep(pause)
            if now()>=deadline:break
            s.send(struct.pack('!I',n)+payload);n+=1
    else:
        n=0;payload=os.urandom(65536);c.settimeout(.2)
        while now()<deadline:
            try:n+=c.send(payload)
            except so.timeout:pass
        c.shutdown(so.SHUT_WR)
    sent_s=now()-t
    try:ping.wait(timeout=6)
    except subprocess.TimeoutExpired:
        ping.terminate();ping.wait(timeout=2)
    log.seek(0);result=log.read();log.close()
    entries=[(int(a),float(b)) for a,b in re.findall(r'icmp_seq=(\d+).*?time=([0-9.]+) ms',result)]
    values=[b for a,b in entries if a>=11]
    sent=[int(x) for x in re.findall(r'(\d+) packets transmitted',result)]
    print(json.dumps(dict(sent=n,requested_sndbuf=sndbuf,kernel_sndbuf=c.getsockopt(so.SOL_SOCKET,so.SO_SNDBUF),send_seconds=round(sent_s,4),ping_sent=sent[0]-10 if sent else None,ping_recv=len(values),rtt_avg=round(statistics.mean(values),3) if values else None,rtt_p95=sorted(values)[math.ceil(len(values)*.95)-1] if values else None,rtt_max=max(values) if values else None,rtt_ms=values)))
if __name__=='__main__':
    role,upf,port,span=sys.argv[1:5];p=int(port);secs=int(span)
    assert upf in ('10.45.0.1','127.0.0.1') and 1<=secs<=180 and 5000<=p<=5600
    if role=='rx':run_rx(upf,p,sys.argv[6:],secs,int(sys.argv[5]))
    elif role=='tx':run_tx(upf,p,sys.argv[5],int(sys.argv[6]),secs,float(sys.argv[7]),int(sys.argv[8]) if len(sys.argv)>8 else 0)
