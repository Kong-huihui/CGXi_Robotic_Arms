"""Validate a finalized private bundle, then run registered own/vendor decoders.

Default is a no-execution plan. --execute is Linux offline only, never SSH/RF.
No decoded payload or LLR values are emitted. Existing output paths are refused.
"""
from pathlib import Path
import argparse,hashlib,json,re
from metadata import load_capture
from run_replay import run


def checked_bundle(directory, registry_path, allow_synthetic=False):
    root=Path(directory).resolve(strict=True)
    if not root.is_dir():raise ValueError('Capture is not a directory')
    def checked_json(leaf):
        p=root/leaf
        if p.is_symlink() or not p.is_file():raise ValueError('Missing regular '+leaf)
        return json.loads(p.read_text(encoding='utf-8')),p.read_bytes()
    summary,_=checked_json('summary.json');provenance,provenance_raw=checked_json('provenance.json')
    if provenance.get('synthetic') is not bool(allow_synthetic):raise ValueError('Synthetic/real mode mismatch')
    if not allow_synthetic and (provenance.get('identity_gate_passed') is not True or provenance.get('radio_stopped') is not True):
        raise ValueError('Real bundle requires launcher identity and stopped-radio proof')
    for k in ('exe_sha256','decoder_library_sha256','source_sha256'):
        if not isinstance(provenance.get(k),str) or not re.fullmatch('[0-9a-f]{64}',provenance[k]):raise ValueError('Missing '+k)
    registry=json.loads(Path(registry_path).read_text(encoding='utf-8'))
    if provenance['decoder_library_sha256']!=registry['adapters']['own']['library_sha256']:
        raise ValueError('Online decoder library differs from registered own replay library')
    for k in ('reserved','written','pending','io_errors','queue_full','invalid','quota_skips'):
        if type(summary.get(k)) is not int or summary[k]<0:raise ValueError('Malformed collector '+k)
    if summary.get('max_records')!=12 or summary.get('max_llr_bytes')!=9600000:raise ValueError('Unexpected capture bounds')
    if summary['pending'] or summary['io_errors'] or summary['reserved']!=summary['written']:
        raise ValueError('Incomplete collector run; preserve raw artifacts for separate review')
    paths=sorted(p for p in root.glob('record-*.json') if re.fullmatch(r'record-[0-9]{3}\.json',p.name))
    if not 1<=len(paths)<=12 or len(paths)!=summary['written']:raise ValueError('Missing/excess finalized records')
    expected={f'record-{i:03d}' for i in range(len(paths))}
    if {p.stem for p in paths}!=expected:raise ValueError('Non-contiguous record ids')
    if {p.name for p in root.glob('record-*.llr16')}!={name+'.llr16' for name in expected}:
        raise ValueError('Missing/orphan raw LLR payload')
    records=[];total=0;provenance_sha=hashlib.sha256(provenance_raw).hexdigest()
    for p in paths:
        if p.is_symlink():raise ValueError('Metadata symlink')
        m,raw,_=load_capture(p)
        if m.get('record_id')!=p.stem or m.get('llr_file')!=p.stem+'.llr16':raise ValueError('Record filename mismatch')
        if m.get('provenance_sha256')!=provenance_sha or m.get('synthetic') is not bool(allow_synthetic):raise ValueError('Record provenance mismatch')
        if type(m.get('online_accepted')) is not bool:raise ValueError('Missing online result')
        if m['online_accepted']!=(m['online_tb_crc_ok'] and not m['online_zero_pdu_rejected']):raise ValueError('Inconsistent online result')
        if m.get('copy_duration_ns',-1)<0:raise ValueError('Invalid copy timing')
        total+=len(raw);records.append({'path':str(p),'record_id':m['record_id'],'mcs':m['mcs'],'A':m['A'],'G':m['G'],
           'nb_rb':m['nb_rb'],'rb_start':m.get('rb_start'),'symbol_start':m.get('symbol_start'),'symbol_count':m.get('symbol_count'),
           'frame':m.get('frame'),'slot':m.get('slot'),'rnti':m.get('rnti'),'copy_start_monotonic_ns':m.get('copy_start_monotonic_ns'),
           'copy_duration_ns':m['copy_duration_ns'],'online_accepted':m['online_accepted'],'llr_sha256':m['llr_sha256']})
    if total>9600000:raise ValueError('Payload quota exceeded')
    high_failure=[r['record_id'] for r in records if not r['online_accepted'] and r['nb_rb']>=250]
    return {'directory':str(root),'records':records,'total_LLR_bytes':total,'collector':summary,'provenance_sha256':provenance_sha,
            'selection_assessment':{'rule':'First two successes and first two failures per MCS19/20/21; starts at process launch, not steady iperf.',
                'prespecified_high_resource_threshold_PRB':250,'high_resource_failed_records':high_failure,
                'has_high_resource_failure_sample':bool(high_failure),
                'limitation':'If no actual high-resource failure is captured, this bundle cannot exclude the observed high-rate PHY cliff. Repeat only as a separately documented diagnostic load if needed.'},
            'limits':['Queue drops/quota skips remain explicit and make this a biased sample.',
                      'A complete bundle is not independent proof that launcher provenance is truthful; root must generate it from verified actual process state.',
                      'No sample does not mean no failures: no eligible MCS or incomplete shutdown must be checked.']}


def main():
    p=argparse.ArgumentParser();p.add_argument('directory');p.add_argument('--registry',required=True)
    p.add_argument('--own-adapter',required=True);p.add_argument('--own-library',required=True)
    p.add_argument('--vendor-adapter',required=True);p.add_argument('--vendor-library',required=True)
    p.add_argument('--output-dir');p.add_argument('--execute',action='store_true')
    p.add_argument('--independent-on-failure',action='store_true');p.add_argument('--synthetic',action='store_true')
    a=p.parse_args();bundle=checked_bundle(a.directory,a.registry,a.synthetic)
    if not a.execute:
        print(json.dumps({'mode':'plan','capture':bundle,'shared_replays':2*len(bundle['records']),
                          'maximum_replays':(4 if a.independent_on_failure else 2)*len(bundle['records'])}));return
    if not a.output_dir:p.error('--execute needs a new --output-dir')
    out=Path(a.output_dir);out.mkdir(mode=0o700,parents=False,exist_ok=False)
    rows=[]
    for record in bundle['records']:
        row={k:v for k,v in record.items() if k!='path'};results={}
        from analyze_llr import analyze
        statistics=analyze(record['path'])
        stats_path=out/(record['record_id']+'-input-statistics.json')
        with stats_path.open('x',encoding='utf-8') as f:json.dump(statistics,f,indent=2);f.write('\n')
        stats_path.chmod(0o600)
        row['input_statistics']=statistics['statistics']
        for layout in ('own','vendor'):
            result=run(record['path'],a.registry,layout,getattr(a,layout+'_adapter'),getattr(a,layout+'_library'),'shared')
            leaf=out/(record['record_id']+'-'+layout+'-shared.json')
            with leaf.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2);f.write('\n')
            leaf.chmod(0o600);results[layout]=result['result']
        pairs=list(zip(results['own']['segments'],results['vendor']['segments']))
        jointly_seen=[(x,y) for x,y in pairs if x['kernel_calls']==1 and y['kernel_calls']==1]
        different=[x['r'] for x,y in jointly_seen if x['packed8_sha256']!=y['packed8_sha256']]
        row.update(own_accepted=results['own']['accepted'],vendor_accepted=results['vendor']['accepted'],
                   same_decoded_SHA=(results['own']['output_sha256']==results['vendor']['output_sha256']) if results['own']['accepted'] and results['vendor']['accepted'] else None,
                   packed8_jointly_observed_CBs=len(jointly_seen),packed8_different_CB_indices=different,
                   same_packed8_SHA=(not different) if len(jointly_seen)==len(pairs) else None)
        if a.independent_on_failure and (not row['online_accepted'] or not row['own_accepted'] or not row['vendor_accepted']):
            for layout in ('own','vendor'):
                result=run(record['path'],a.registry,layout,getattr(a,layout+'_adapter'),getattr(a,layout+'_library'),'independent')
                leaf=out/(record['record_id']+'-'+layout+'-independent.json')
                with leaf.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2);f.write('\n')
                leaf.chmod(0o600);row[layout+'_independent_accepted']=result['result']['accepted']
        rows.append(row)
    summary={'capture':bundle,'rows':rows,'RF':False,'limits':['Online vs serial differences may reflect scheduling/shared abort or context.','Own vs vendor native libraries use different SIMD ISAs, so disagreement is not source-only proof.','Independent-abort replay is diagnostic; it never changes live ACK/CRC decisions.']}
    target=out/'comparison.json';target.write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8');target.chmod(0o600)
    print(json.dumps({'output':str(target),'records':len(rows),'online_failures':sum(not r['online_accepted'] for r in rows),'own_offline_failures':sum(not r['own_accepted'] for r in rows),'vendor_offline_failures':sum(not r['vendor_accepted'] for r in rows)}))
if __name__=='__main__':main()
