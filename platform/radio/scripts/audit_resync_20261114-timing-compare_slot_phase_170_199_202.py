"""Local-only exact-TBS comparison; preserve actual TCP window and sparse trace scope."""
import collections,json,re,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import main_window_phy as m
ROOT=m.ROOT
def compare(case):
    result=m.load(ROOT/'evidence'/(case+'-tcp')/'result.json')
    window=m.time_window(result,m.load(ROOT/'evidence'/(case+'-tcp')/'client.json'),m.load(ROOT/'evidence'/(case+'-control')/'outcome.json'))
    groups=collections.defaultdict(collections.Counter);all_groups=collections.defaultdict(collections.Counter)
    quarters=collections.defaultdict(collections.Counter);sampleframes=collections.defaultdict(collections.Counter);excluded=collections.Counter()
    examples={};path=ROOT/'private_snapshots/recent'/case/'ue/radio.log'
    offset=window['host_clock_offsets']['ue'];u=window['clock_half_RTT_uncertainty_seconds']['ue'];a,b=window['definite_window']
    with path.open('rb') as f:
      for line,raw in enumerate(f,1):
        if not raw.endswith(b'\n') or b'HARQ_LINK site=UE_CRC ' not in raw:continue
        pairs=m.FIELDS.findall(raw.decode('utf8','replace'));r={k:int(v) if re.fullmatch(r'-?\d+',v) else v for k,v in pairs}
        if len(r)!=len(pairs) or r.get('tag')!=2 or r.get('mcs')!=19 or r.get('rv')!=0:continue
        wall=r['wall_ns']/1e9-offset;where=m.classification((wall-u,wall+u),window);excluded[where]+=1
        if where!='interior':continue
        all_groups[(r['dl_s'],r['dl_f']%2)]['n']+=1;all_groups[(r['dl_s'],r['dl_f']%2)]['fail']+=1-r['crc']
        if (r['tbs_bits'],r['segments']) not in ((56368,7),(118896,15)):continue
        key=(r['tbs_bits'],r['segments'],r['dl_s'],r['dl_f']%2)
        groups[key]['n']+=1;groups[key]['fail']+=1-r['crc']
        q=min(3,int(4*(wall-a)/(b-a)));quarters[(r['tbs_bits'],r['dl_s'],r['dl_f']%2,q)]['n']+=1
        quarters[(r['tbs_bits'],r['dl_s'],r['dl_f']%2,q)]['fail']+=1-r['crc']
        samplekey=(r['tbs_bits'],r['dl_s'],r['dl_f']%2,r['f']%31,r['k1'])
        sampleframes[samplekey]['n']+=1;sampleframes[samplekey]['fail']+=1-r['crc']
        examples.setdefault(str(key),{'line':line,'frame':r['dl_f'],'feedback_frame':r['f'],'k1':r['k1'],'prb':r['prb'],'symbol':r['symbol']})
    return {'case':case,'window':window,'receiver_mbps':result['receiver_mbps'],'selected_MCS19_RV0_window_counts':dict(excluded),
      'exact_tbs_by_slot_parity':[dict(zip(('tbs_bits','C','slot','parity'),k),**v) for k,v in sorted(groups.items())],
      'all_MCS19_RV0_by_slot_parity':[dict(slot=k[0],parity=k[1],**v) for k,v in sorted(all_groups.items())],
      'quarters':[dict(zip(('tbs_bits','slot','parity','quarter'),k),**v) for k,v in sorted(quarters.items())],
      'sampling':[dict(zip(('tbs_bits','slot','parity','feedback_sfn_mod31','k1'),k),**v) for k,v in sorted(sampleframes.items())],
      'examples':examples,'log_sha256':m.sha(path)}
if __name__=='__main__':
    out={'scope':'Only LF-complete, timestamp-filtered interior MCS19 RV0 traces. Sparse feedback-SFN stride31 sampling; not whole-run BLER. Same TBS/C does not prove same RB start, TDA or DMRS.',
         'cases':[compare(c) for c in ('long170','recovery199','long202')]}
    dest=Path(__file__).resolve().parent/'main_window_phy/170-199-202-exact-slot-phase.json'
    dest.write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({'output':str(dest),'cases':[{k:c[k] for k in ('case','receiver_mbps','exact_tbs_by_slot_parity')} for c in out['cases']]},indent=2))
