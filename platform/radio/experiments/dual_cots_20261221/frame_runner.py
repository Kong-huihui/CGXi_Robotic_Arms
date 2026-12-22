from paired_runner import run,addr,net
import json,shlex,time,concurrent.futures as cf
def frames(g,peers,folder,tag,secs=120,size=12000,fps=10,port=5510):
    names=list(peers);assert len(names)==2
    ips=[peers[k][1] for k in names]
    def snapshot():
        for c,ip,dev in peers.values():addr(c,ip,dev)
        return {k:net(c,dev) for k,(c,_,dev) in peers.items()}|{'UPF':net(g,'ogstun')}
    out=folder/(tag+'.json');assert not out.exists()
    src=(folder/'frame_probe.py').read_text('utf8')
    pre=snapshot()
    args=f' 10.45.0.1 {port} {secs} {size} {fps} '
    cmd=f'timeout {secs+35} python3 -c '+shlex.quote(src)+' '
    start=run(g,'date -Is')
    rec=dict(start=start,duration=secs,protocol='TCP-ACK',size=size,fps=fps)
    with cf.ThreadPoolExecutor(3) as ex:
        sv=ex.submit(run,g,cmd+'rx'+args+' '.join(ips),secs+40)
        time.sleep(.6)
        clients=[ex.submit(run,peers[k][0],cmd+'tx'+args+peers[k][1],secs+40) for k in names]
        try:
            bins=json.loads(sv.result())
            for i,k in enumerate(names):
                st=json.loads(clients[i].result())
                rec[k]=dict(**st,complete_frames=bins[i],Mbps=round(sum(bins[i])*size*8e-6/secs,6))
            rec['total']=sum(rec[k]['Mbps'] for k in names)
            rec['both_nonempty_s']=sum(bool(x and y) for x,y in zip(*bins))
            post=snapshot()
            rec['counters']={k:[y-x for y,x in zip(post[k],pre[k])] for k in pre}
            rec['paths_verified']=all(rec['counters'][k][0]>=size*sum(bins[i]) for i,k in enumerate(names)) and rec['counters']['UPF'][1]>=size*sum(map(sum,bins))
        except Exception as e:
            rec['failure']=type(e).__name__
            print(str(e)[-180:])
    out.write_text(json.dumps(rec,indent=1),encoding='utf8')
    print(tag,rec.get('failure','ok'),rec.get('paths_verified'),rec.get('both_nonempty_s'),rec.get('total'))
    for k in names:print(k,{x:y for x,y in rec.get(k,{}).items() if not isinstance(y,list)})
    return rec
