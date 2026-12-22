"""Analyze already-collected sparse HARQ metadata. Local files only."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import statistics
from correlate import read_trace, correlate, readable, choose, TraceRows

def stats(values):
    values=sorted(values)
    if not values:return {'n':0}
    return {'n':len(values),'min':values[0],'median':statistics.median(values),
            'p90':values[int(.9*(len(values)-1))],'p95':values[int(.95*(len(values)-1))],'max':values[-1]}
def count(values):
    return {str(k):v for k,v in sorted(collections.Counter(values).items(),key=lambda item:str(item[0]))}
def analyze(case,compact=False):
    root=Path(__file__).resolve().parents[1]
    outcome=json.loads((root/'evidence'/f'{case}-control'/'outcome.json').read_text())
    offsets={r:outcome['pre_rf_clock_calibration'][r]['selected']['host_ahead_seconds']for r in ('gnb','ue')}
    logs=root/'private_snapshots/recent'/case
    g,gs=read_trace(logs/'gnb/radio.log','gnb',offsets['gnb'])
    u,us=read_trace(logs/'ue/radio.log','ue',offsets['ue'])
    result=correlate(g,u,gs+us)
    expected_sites={('gnb','GNB_PHY'),('gnb','GNB_MAC'),('ue','UE_CRC'),('ue','UE_MAC'),('ue','UE_GEN')}
    sampling={}
    for status in gs+us:
        if status.get('state') not in ('ready','running'):continue
        key=(status['role'],status['site'])
        if key not in expected_sites:continue
        stride=status.get('sample_stride',128)
        assert stride in (31,128) and status.get('sample_offset',0)==0,('Invalid sampling',status)
        sampling.setdefault(key,set()).add((stride,'sample_stride' not in status))
    assert set(sampling)==expected_sites,('Missing collector sampling state',expected_sites-set(sampling))
    strides={stride for values in sampling.values() for stride,legacy in values}
    assert len(strides)==1,('Inconsistent cross-host sampling',sampling)
    stride=next(iter(strides))
    assert stride==128 or all(not legacy for values in sampling.values() for value,legacy in values)
    result['sampling']={'stride':stride,'offset':0,'cross_host_uniform':True,
                        'sites':{role+':'+site:[{'stride':v,'legacy128':legacy}for v,legacy in sorted(values)]for (role,site),values in sampling.items()}}
    out=Path(__file__).resolve().parent
    if not compact:
        (out/f'{case}-links.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
        (out/f'{case}-links.txt').write_text(readable(result),encoding='utf8')
    summary={'case':case,'clock_offsets_host_ahead_seconds':offsets,'counts':result['counts'],'sampling':result['sampling'],
             'collector_status':result['collector_status'],'collector_accounting':{},'classes':{}}
    summary['provenance']={'logs':{role:{'sha256':hashlib.sha256((logs/role/'radio.log').read_bytes()).hexdigest(),
                                      'bytes':(logs/role/'radio.log').stat().st_size}for role in ('gnb','ue')},
                           'analysis_code_sha256':{name:hashlib.sha256((out/name).read_bytes()).hexdigest()for name in ('summarize_trace.py','correlate.py')},
                           'output_mode':'summary_with_bounded_examples' if compact else 'full_links_and_summary'}
    for key,status in result['collector_status'].items():
        role,site=key.split(':');rows=[r for r in (g if role=='gnb' else u)if r['site']==site]
        summary['collector_accounting'][key]={
            'parsed_records':len(rows),'last_accepted':status.get('accepted'),'last_read':status.get('read'),
            'last_dropped':status.get('dropped'),'last_output_errors':status.get('output_errors'),
            'all_accepted_parsed_and_read':len(rows)==status.get('accepted')==status.get('read'),
            'sequence_unique':len({r['seq']for r in rows})==len(rows),
            'any_reported_drop_or_io_error':any(s.get('dropped',0)or s.get('output_errors',0)for s in gs+us if s['role']==role and s['site']==site)}
    for classification in result['counts']:
        links=[r for r in result['links']if r['classification']==classification]
        rows=[r for r in links if all(k in r['chain']for k in ('ue_crc','ue_dci','ue_ack','ue_gen','gnb_phy'))]
        entry={'n':len(links),'complete_for_timing':len(rows)}
        for site,fields in [('ue_crc',('mcs','tbs_bits','segments','done_segments','iter_limit','rv','dl_s')),
                            ('gnb_mac',('round',)),('gnb_phy',('ack','conf','snr10'))]:
            entry[site]={field:count(r['chain'][site][field]for r in rows)for field in fields}
        entry['done_segments_vs_total']=count((r['chain']['ue_crc']['done_segments'],r['chain']['ue_crc']['segments'])for r in rows)
        entry['dci_to_crc_us']=stats((r['chain']['ue_crc']['mono_ns']-r['chain']['ue_dci']['mono_ns'])/1000 for r in rows)
        entry['ack_to_config_us']=stats((r['chain']['ue_config']['mono_ns']-r['chain']['ue_ack']['mono_ns'])/1000 for r in rows)
        entry['config_to_generation_us']=stats((r['chain']['ue_gen']['mono_ns']-r['chain']['ue_config']['mono_ns'])/1000 for r in rows)
        for field in ('crc_to_ack_build_us','ack_build_to_generation_us'):
            entry[field]=stats(r[field]for r in rows if field in r)
        entry['distinct_pucch_generations']=len({r['chain']['ue_gen']['seq']for r in rows})
        if classification!='ack_success':
            entry['links']=links[:12] if compact else links
            if compact:entry['example_limit']=12
        summary['classes'][classification]=entry
    crcs=TraceRows(r for r in u if r['tag']==2);acks=[r for r in u if r['tag']==3]
    matches=[]
    for ack in acks:
        crc,why=choose(crcs,ack,2,[('pid',ack['pid']),('cw',ack['cw'])])
        matches.append({'matched':crc is not None,'reason':why,
                        'crc_equals_selected_ack':crc['crc']==ack['ack']if crc else None,
                        'crc_before_ack':crc['mono_ns']<=ack['mono_ns']if crc else None})
    summary['all_sampled_UE_including_non_PUCCH0']={
        'tags':count(r['tag_name']for r in u),'crc_results':count((r['crc'],r['rv'])for r in crcs),
        'ack_readiness':count(r['ready']for r in acks),'ack_crc_join':count(tuple(sorted(x.items()))for x in matches),
        'early_returns':sum(r['tag']==8 for r in u),
        'note':'Only complete PUCCH0 chains are compared with GNB PHY here; larger codebooks/other feedback paths can produce extra UE records.'}
    summary['sampled_first_transmission_by_MCS']={}
    for mcs in sorted({r['mcs']for r in crcs if r['rv']==0}):
        rows=[r for r in crcs if r['rv']==0 and r['mcs']==mcs]
        summary['sampled_first_transmission_by_MCS'][str(mcs)]={'n':len(rows),'crc_fail':sum(r['crc']==0 for r in rows)}
    summary['limitations']=[
        f'Sampling is deterministic feedback SFN%{stride}==0, resetting at SFN1024, not random. It can correlate with SSB/other periodic phases; sample proportions are not whole-run BLER.',
        'A failed LDPC segment sets a shared per-TB abort flag, so many incomplete segments do not establish whole-waveform corruption. Finite worker scheduling and early abort can leave most segments unfinished after one failure.',
        'DCI-to-CRC includes demodulation, scheduling and decoder work. Early failure can be faster because abort skips remaining segments.',
        'Ready ACK and returned PUCCH generation do not prove that IFFT/DMA/RF transmission met its physical deadline.',
        'Existing int16 LLR rail=0 does not exclude later rate-dematched int8 saturation. No such LLR samples are added by this trace.',
        'ACK bits within one PUCCH share a physical transmission and are not independent failure observations.'
    ]
    summary['config_to_generation_scope']='Includes remaining UL MAC/interface work, processSlotTX scheduling/barrier handoff, TX buffer preparation, PUSCH encoding/generation, optional SRS and PUCCH generation. Does not distinguish these sub-stages and excludes later IFFT and RU write.'
    (out/f'{case}-summary.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'case':case,'counts':summary['counts'],'collector_all_clean':all(x['all_accepted_parsed_and_read']and not x['any_reported_drop_or_io_error']for x in summary['collector_accounting'].values()),'sampled_first_transmission_by_MCS':summary['sampled_first_transmission_by_MCS']},indent=2))
    return summary
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('cases',nargs='+');p.add_argument('--compact',action='store_true',help='Summary plus at most12 counterexamples/class; no full links dump');a=p.parse_args()
    for case in a.cases:analyze(case,a.compact)
