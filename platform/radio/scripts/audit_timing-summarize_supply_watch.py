import json
from pathlib import Path
import sys

session=sys.argv[1]
p=sorted(Path(__file__).parent.glob('gnb-supply-watch-'+session+'-*.jsonl'))[-1]
snapshots=[json.loads(x) for x in p.read_text().splitlines() if json.loads(x).get('phase')=='snapshot']
out=[]
for before,after in zip(snapshots,snapshots[1:]):
    dt=after['wall_unix']-before['wall_unix'];old={x['tid']:x for x in before['threads']};rows=[]
    for t in after['threads']:
        b=old.get(t['tid'])
        if not b or b['start_ticks']!=t['start_ticks']:continue
        rows.append({'tid':t['tid'],'comm':t['comm'],'policy':t['policy'],'priority':t['priority'],'affinity':t['affinity'],'cpu':t['cpu'],'state':t['state'],'wchan':t['wchan'],'cpu_pct':100*(t['schedstat'][0]-b['schedstat'][0])/1e9/dt,'run_delay_ms':(t['schedstat'][1]-b['schedstat'][1])/1e6})
    out.append({'before':before['wall_unix'],'after':after['wall_unix'],'interval_s':dt,'threads':rows,'owned_udp':after['owned_udp_sockets'],'netns_udp_delta':{k:after['netns_udp_snmp'][k]-before['netns_udp_snmp'][k] for k in after['netns_udp_snmp']}})
output=p.with_name(session+'-supply-summary.json')
output.write_text(json.dumps(out,indent=2)+'\n',encoding='utf-8')
for block in out:
    print('INTERVAL',block['before'],block['after'])
    print('UDP',block['owned_udp'],block['netns_udp_delta'])
    for t in block['threads']:
        if t['comm'].startswith('GTPrx') or t['comm'] in ('pdcp_timer','RLC queue','PDCP data ind','L1_tx_thread','ru_thread','lcore-worker-4'):
            print(t['tid'],t['comm'],'policy',t['policy'],t['priority'],'aff',t['affinity'],'cpu',t['cpu'],'runtime%',round(t['cpu_pct'],3),'delayms',round(t['run_delay_ms'],3),t['state'],t['wchan'])
