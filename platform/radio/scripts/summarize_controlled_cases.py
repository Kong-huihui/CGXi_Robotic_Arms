"""Summarize retained measurements without exposing raw radio/authentication logs."""
import argparse
import json
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('cases',nargs='+')
a=p.parse_args()
for name in a.cases:
    paths=list((Path('evidence')/(name+'-tcp')).glob('result.json'))
    paths+=list((Path('evidence')/(name+'-udp')).glob('result.json'))
    if not paths:
        print(json.dumps({'case':name,'measurement':'not_found'}))
        continue
    d=json.loads(paths[0].read_text(encoding='utf-8'))
    row={k:d.get(k) for k in ('name','protocol','direction','streams','congestion','receiver_mbps','full_window','error')}
    row['retransmits']=(d.get('sender') or {}).get('retransmits')
    before,after=(d.get('transport_'+part,{}) for part in ('before','after'))
    row['transport']={}
    for role in ('gnb','ue'):
        def stats(snapshot):
            return snapshot.get(role,{}).get('ports',{}).get('0',{}).get('stats',{}).get('/ethdev/stats',{})
        b,e=stats(before),stats(after)
        values={k:e[k]-b[k] for k in ('ipackets','imissed','ierrors','rx_nombuf','oerrors') if k in b and k in e}
        if values.get('ipackets') is not None and values.get('imissed') is not None:
            total=values['ipackets']+values['imissed']
            values['missing_fraction']=values['imissed']/total if total else None
        def xstats(snapshot):
            return snapshot.get(role,{}).get('ports',{}).get('0',{}).get('xstats',{}).get('/ethdev/xstats') or {}
        bx,ex=xstats(before),xstats(after)
        values['extended_deltas']={k:ex[k]-bx[k] for k in bx.keys()&ex.keys()
                                  if any(s in k for s in ('discard','error','buffer','drop'))}
        row['transport'][role]=values
    row['gtp_drop_deltas']={}
    for role in ('gnb','upf'):
        b=before.get('gtp_udp',{}).get(role,{}).get('sockets',[])
        e=after.get('gtp_udp',{}).get(role,{}).get('sockets',[])
        if len(b)==len(e)==1 and b[0]['inode']==e[0]['inode']:
            row['gtp_drop_deltas'][role]=e[0]['drops']-b[0]['drops']
    print(json.dumps(row,ensure_ascii=False))
