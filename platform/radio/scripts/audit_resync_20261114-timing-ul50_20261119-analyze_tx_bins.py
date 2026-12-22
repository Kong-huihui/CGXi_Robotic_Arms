"""Count only TX bins wholly within the UE sender's requested traffic window."""
from pathlib import Path
import hashlib,json,sys
ROOT=Path(__file__).resolve().parents[3]

def one(case):
    client_path=ROOT/'evidence'/(case+'-tcp')/'client.json'
    proof_path=ROOT/'private_snapshots/recent'/case/'ue/ul-table-final.json'
    client=json.loads(client_path.read_text());proof=json.loads(proof_path.read_text())
    assert proof['verified'] and proof['same_generation_stopped'] and proof['log_prefix_verified']
    obs=proof['observed']['tx_observer'];assert obs['verified']
    start=client['start']['timestamp']['timesecs']
    duration=client['start']['test_start']['duration']
    # Client timestamp has only integer seconds. Both timestamps are from the
    # UE CLOCK_REALTIME, so no cross-host clock offset is introduced here.
    lo=start+1.05;hi=start+duration-.05
    bins=sorted(obs['bins'],key=lambda x:x['bin']);selected=[]
    for a,b in zip(bins,bins[1:]):
        left=a['first_wall_ns']/1e9;right=b['first_wall_ns']/1e9
        if b['bin']!=a['bin']+1 or not 4.9<right-left<5.1:continue
        if lo<=left<right<=hi:selected.append(a)
    total={k:sum(x[k] for x in selected) for k in ('calls','components','clipped')}
    assert selected and total['components']>0
    return {'case':case,'factor':obs.get('factor',16),'bins':[x['bin'] for x in selected],
            'selected_totals':total,'clipped_component_fraction':total['clipped']/total['components'],
            'full_process_totals':obs['totals'],'scope':'Whole5sTX bins inside requested sender window, including idle samples. This is numeric saturation, not measured RF EVM/ACLR or loss.',
            'provenance':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (client_path,proof_path)}}

if __name__=='__main__':
    rows=[one(c) for c in sys.argv[1:]]
    for row in rows:
        (Path(__file__).parent/(row['case']+'-tx-bins.json')).write_text(json.dumps(row,indent=2)+'\n')
    print(json.dumps(rows,indent=2))
