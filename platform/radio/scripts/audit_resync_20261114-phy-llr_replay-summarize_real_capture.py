"""Sanitized actual replay and conditional PRB reliability aggregates, no RF."""
from pathlib import Path
import argparse,hashlib,json
import numpy as np
from metadata import load_capture

def analyze(capture,replay):
    comparison=json.loads((replay/'comparison.json').read_text());rows=[]
    for row in comparison['rows']:
        m,raw,_=load_capture(capture/(row['record_id']+'.json'))
        v=np.frombuffer(raw,dtype='<i2').astype(np.int32);a=np.abs(v)
        assert m['Qm']==6 and m['layers']==1 and m['dmrs_cdm_groups']==1
        by_rb=np.zeros((m['nb_rb'],6),dtype=np.float64);counts=np.zeros(m['nb_rb'],dtype=np.int64)
        low=np.zeros(m['nb_rb'],dtype=np.int64);symbols=[];offset=0
        for symbol in range(m['symbol_start'],m['symbol_start']+m['symbol_count']):
            re_per_rb=6 if m['dmrs_mask']&(1<<symbol) else 12
            n=m['nb_rb']*re_per_rb*6
            x=a[offset:offset+n].reshape(m['nb_rb'],re_per_rb,6)
            by_rb+=x.sum(axis=1);counts+=re_per_rb
            low+=(x<4).sum(axis=(1,2))
            symbols.append({'symbol':symbol,'data_RE_per_RB':re_per_rb,'mean_abs':float(x.mean()),
                'mean_abs_by_Qm_position':x.mean(axis=(0,1)).tolist()})
            offset+=n
        assert offset==m['G'],'Conditional symbol/PRB mapping does not fit actual G'
        groups=[]
        for lo,hi in [(0,95),(96,123),(124,143),(144,215),(216,233),(234,272)]:
            begin=max(lo,m['rb_start']);end=min(hi+1,m['rb_start']+m['nb_rb'])
            if begin>=end:continue
            s=slice(begin-m['rb_start'],end-m['rb_start']);den=int(counts[s].sum())
            groups.append({'RB_start':begin,'RB_last':end-1,'mean_abs':float(by_rb[s].sum()/(den*6)),
                'mean_abs_by_Qm_position':(by_rb[s].sum(axis=0)/den).tolist(),
                'abs_less4_fraction':float(low[s].sum()/(den*6))})
        layouts={}
        mode='shared' if row['online_accepted'] else 'independent'
        for layout in ('own','vendor'):
            result=json.loads((replay/(row['record_id']+'-'+layout+'-'+mode+'.json')).read_text())['result']
            observed=[s['packed8_statistics'] for s in result['segments'] if s.get('packed8_statistics',{}).get('observed')]
            den=sum(s['data_samples'] for s in observed)
            layouts[layout]={'accepted':result['accepted'],'tb_crc_ok':result['tb_crc_ok'],
                'zero_pdu_rejected':result['zero_pdu_rejected'],'processed_segments':result['processed_segments'],
                'input_unchanged':result['input_unchanged'],'mode':mode,
                'not_completed_CB_indices':[s['r'] for s in result['segments'] if not s['completed']],
                'iterations':[s['iterations'] for s in result['segments']],
                'packed8_sha256':[s['packed8_sha256'] for s in result['segments']],
                'decoded_sha256_if_accepted':result['output_sha256'] if result['accepted'] else None,
                'packed8_boundary_fraction_excluding_filler_puncture':sum(s['minus128']+s['plus127'] for s in observed)/den,
                'packed8_zero_fraction_excluding_filler_puncture':sum(s['zero'] for s in observed)/den,
                'puncture_nonzero':sum(s['puncture_nonzero'] for s in observed),
                'filler_not127':sum(s['filler_not127'] for s in observed)}
        same=layouts['own']==layouts['vendor']
        # Both adapter execution paths are compared after excluding the label.
        rows.append({'record_id':row['record_id'],
            'metadata':{k:m[k] for k in ('mcs','A','G','nb_rb','rb_start','symbol_start','symbol_count','dmrs_mask',
                'dmrs_cdm_groups','frame','slot','C','K','Z','F','max_iterations','copy_duration_ns','online_processed_segments','online_accepted')},
            'llr_sha256':m['llr_sha256'],'original_online_not_completed_CB_indices':[i for i,x in enumerate(m['online_decode_success']) if not x],
            'shared_replay_all_CBs_packed8_identical':row['same_packed8_SHA'],
            'independent_or_success_replay_all_outputs_identical':same,
            'replay':layouts,'input_statistics':row['input_statistics'],
            'conditional_frequency_groups':groups,'conditional_symbol_statistics':symbols})
    return {'case':'llrcap213','records':rows,'collector':comparison['capture']['collector'],
        'selection':comparison['capture']['selection_assessment'],
        'summary':{'records':len(rows),'online_pass':sum(r['metadata']['online_accepted'] for r in rows),
            'own_offline_pass':sum(r['replay']['own']['accepted'] for r in rows),
            'vendor_offline_pass':sum(r['replay']['vendor']['accepted'] for r in rows),
            'all_compared_packed8_crc_iterations_identical':all(r['independent_or_success_replay_all_outputs_identical'] for r in rows),
            'right_half_even_slot0_failure_captured':any(not r['metadata']['online_accepted'] and r['metadata']['slot']==0 and r['metadata']['frame']%2==0 and r['metadata']['rb_start']==144 for r in rows),
            'MCS21_samples':sum(r['metadata']['mcs']==21 for r in rows),
            'copy_microseconds_range':[min(r['metadata']['copy_duration_ns'] for r in rows)/1000,max(r['metadata']['copy_duration_ns'] for r in rows)/1000]},
        'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'comparison_sha256':hashlib.sha256((replay/'comparison.json').read_bytes()).hexdigest(),
        'limits':['8 early deterministically selected TBs are not a BLER estimate or a throughput explanation.',
          'Four failed actual RV0 TBs remain failed with both serial libraries and independent per-CB abort; real-time scheduling alone cannot recover these exact supplied LLRs.',
          'This does not exclude RF/IQ/channel estimation/demapping, missed DCI, other code paths, shared upstream bugs, or errors in producing the live LLRs.',
          'PRB mapping is conditional on current Type1 contiguous allocation, one layer, Type1 DMRS, no CSI/PTRS holes, BWPstart0; G exactly matches. Magnitudes are confidence proxies, not SINR/EVM/BER.',
          'No known TX bits: balanced signs/Qm distributions cannot prove correct bit ordering; decoded hashes compare successful reconstructions only.',
          'Pre-unmatch int16 values beyond int8 are not final clip counts; packed8 endpoint occupancy likewise does not prove that reducing scale improves decoding.',
          'Capture post-CRC copy changes ACK timing; throughput of this diagnostic is not acceptance. Raw inputs and decoded data remain private.']}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('capture',type=Path);p.add_argument('replay',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=analyze(a.capture,a.replay);a.output.write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r['summary']))
