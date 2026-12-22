from pathlib import Path
import argparse,json
p=argparse.ArgumentParser();p.add_argument('case');a=p.parse_args()
b=Path(__file__).parent
events=[json.loads(line) for line in (b/(a.case+'_ue_thread_observer.jsonl')).read_text(encoding='utf-8').splitlines()]
snaps=[e for e in events if e['event']=='snapshot']
assert len(snaps)==2,'Need completed20/40-second snapshots'
x,y=snaps;elapsed=y['elapsed_seconds']-x['elapsed_seconds']
def deltas(first,second):
 old={(t['tid'],t['start_ticks']):t for t in first};rows=[]
 for t in second:
  previous=old.get((t['tid'],t['start_ticks']))
  if previous is None:continue
  d=[b-a for a,b in zip(previous['schedstat'],t['schedstat'])]
  rows.append({'tid':t['tid'],'name':t['comm'],'policy':t['policy'],'priority':t['sched_priority'],
               'affinity_before':previous['affinity'],'affinity_after':t['affinity'],
               'cpu_before':previous['cpu'],'cpu_after':t['cpu'],'wchan_before':previous['wchan'],'wchan_after':t['wchan'],
               'state_before':previous['state'],'state_after':t['state'],
               'runtime_seconds':d[0]/1e9,'runqueue_wait_seconds':d[1]/1e9,'timeslices':d[2],
               'runtime_percent_wall':100*d[0]/1e9/elapsed,'runqueue_wait_percent_wall':100*d[1]/1e9/elapsed})
 return sorted(rows,key=lambda r:r['runqueue_wait_seconds'],reverse=True)
rows=deltas(x['threads'],y['threads']);peers=deltas(x['peers'],y['peers'])
target_names=['pdcp_timer','RLC queue','PDCP data ind','UEthread_0']
out={'case':a.case,'elapsed_seconds':elapsed,'targets':[r for r in rows if r['name'] in target_names],
     'all_ue_threads':rows,'same_identity_external_peers':peers,
     'snapshots_cost_seconds':[x['duration_seconds'],y['duration_seconds']],
     'caveat':'Only two snapshots; cumulative schedstat deltas quantify runnable wait, not mutex hold intervals. wchan/currentCPU are endpoints. Peers cover target actual CPUs only and may migrate. No observer writes to production state.'}
(b/(a.case+'_ue_thread_analysis.json')).write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps({'case':a.case,'elapsed':elapsed,'targets':out['targets'],'worst_wait':rows[:8],
                 'snapshot_cost':out['snapshots_cost_seconds']},indent=2))
