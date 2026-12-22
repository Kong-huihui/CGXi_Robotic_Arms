"""Bounded derived-LLR experiment on idle Linux only; never edits true capture.

Five prespecified cells: arithmetic-floor shift1/2/3 at8iterations, and original
amplitude at12/16iterations. Both registered real decoders, independent CB abort.
Derived metadata is explicitly synthetic/transformed; inherited online fields
refer ONLY to the immutable original observation, never to these new vectors.
"""
from pathlib import Path
from array import array
import argparse,copy,hashlib,json,os,sys
from metadata import load_capture,validate_metadata
from run_replay import run

VARIANTS=((1,8),(2,8),(3,8),(0,12),(0,16))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dump(p,value):
    with Path(p).open('x',encoding='utf-8') as f:json.dump(value,f,indent=2);f.write('\n')
    Path(p).chmod(0o600)

def matrix(capture,baseline,output,registry,assets):
    if os.name!='posix':raise ValueError('Offline Linux only')
    capture=Path(capture).resolve(strict=True);baseline=Path(baseline).resolve(strict=True)
    sources=sorted(capture.glob('record-*.json'));sources=[x for x in sources if not x.name.endswith('.raw.json')]
    if len(sources)!=8:raise ValueError('This approved matrix is exactly the8 records fromllrcap213')
    protected={str(p):sha(p) for p in [*capture.iterdir(),*baseline.iterdir()] if p.is_file()}
    output=Path(output);output.mkdir(mode=0o700,exist_ok=False)
    original_provenance=json.loads((capture/'provenance.json').read_text())
    assert original_provenance['synthetic'] is False and original_provenance['radio_stopped'] is True
    rows=[]
    try:
        for shift,iterations in VARIANTS:
            label=f'shift{shift}-iter{iterations}';directory=output/label;directory.mkdir(mode=0o700)
            provenance={'synthetic':True,'kind':'derived_actual_LLR_offline_transform_only',
                'original_provenance_sha256':sha(capture/'provenance.json'),
                'source_case':original_provenance['case'],'source_executable_sha256':original_provenance['exe_sha256'],
                'transform':{'arithmetic_floor_right_shift':shift,'max_iterations':iterations},
                'fresh_RV0_soft_history':True,'never_executed_online':True,
                'online_fields_in_metadata':'Inherited original observation only, NOT the transformed vector outcome'}
            dump(directory/'provenance.json',provenance)
            for source in sources:
                m,raw,_=load_capture(source);assert m['synthetic'] is False and m['max_iterations']==8
                values=array('h');values.frombytes(raw)
                if sys.byteorder!='little':values.byteswap()
                transformed=array('h',(int(v)//(1<<shift) for v in values))
                if sys.byteorder!='little':transformed.byteswap()
                data=transformed.tobytes();derived=copy.deepcopy(m)
                derived.update(synthetic=True,max_iterations=iterations,llr_sha256=hashlib.sha256(data).hexdigest(),
                    provenance_sha256=sha(directory/'provenance.json'),
                    diagnostic_derivation={'label':label,'source_metadata_sha256':sha(source),
                        'source_llr_sha256':m['llr_sha256'],'source_online_accepted':m['online_accepted'],
                        'online_fields_scope':'SOURCE observation only; no online outcome for transformed vector',
                        'right_shift_floor':shift,'new_iteration_limit':iterations})
                # input_shift stays0: the unchanged decoder pack path consumes a
                # separately rescaled int16 vector. Its soft history is fresh.
                payload=directory/derived['llr_file'];payload.write_bytes(data);payload.chmod(0o600)
                meta=directory/(derived['record_id']+'.json');validate_metadata(derived);dump(meta,derived)
                baseline_own=json.loads((baseline/(m['record_id']+'-own-shared.json')).read_text())['result']
                expected_hash=baseline_own['output_sha256'] if baseline_own['accepted'] else None
                outcomes={}
                for layout in ('own','vendor'):
                    actual=run(meta,registry,layout,assets[layout]['adapter'],assets[layout]['library'],'independent')
                    dump(directory/(m['record_id']+'-'+layout+'.json'),actual)
                    r=actual['result']
                    outcomes[layout]={'accepted':r['accepted'],'tb_crc_ok':r['tb_crc_ok'],
                        'zero_pdu_rejected':r['zero_pdu_rejected'],'processed_segments':r['processed_segments'],
                        'not_completed_CB_indices':[s['r'] for s in r['segments'] if not s['completed']],
                        'iterations':[s['iterations'] for s in r['segments']],
                        'output_sha256_if_accepted':r['output_sha256'] if r['accepted'] else None,
                        'matches_original_successful_payload':r['output_sha256']==expected_hash if r['accepted'] and expected_hash else None,
                        'input_unchanged':r['input_unchanged'],'elapsed_ns':r['elapsed_ns']}
                rows.append({'variant':label,'record_id':m['record_id'],'mcs':m['mcs'],'A':m['A'],
                    'nb_rb':m['nb_rb'],'rb_start':m['rb_start'],'frame':m['frame'],'slot':m['slot'],
                    'original_online_accepted':m['online_accepted'],'source_llr_sha256':m['llr_sha256'],
                    'derived_llr_sha256':derived['llr_sha256'],'outcomes':outcomes,
                    'same_success_payload_between_libraries':outcomes['own']['output_sha256_if_accepted']==outcomes['vendor']['output_sha256_if_accepted'] if outcomes['own']['accepted'] and outcomes['vendor']['accepted'] else None})
        summary={label:{layout:sum(r['outcomes'][layout]['accepted'] for r in rows if r['variant']==label) for layout in ('own','vendor')} for label in sorted({r['variant'] for r in rows})}
        report={'status':'complete_offline_transformed_experiment','synthetic_transformed':True,'RF':False,
            'prespecified_variants':[{'shift':s,'iterations':i} for s,i in VARIANTS],'decoder_calls':len(rows)*2,
            'summary_pass_counts_of8':summary,'rows':rows,'source_code_sha256':sha(__file__),
            'source_original_bundle_modified':False,
            'limits':['Derived signed-int16 arithmetic-floor shifts are diagnostic, not live decoder input-shift implementation equivalence.',
                'Both libraries use genuine CB/global TB CRC and zero-PDU rejection; no modified success decision.',
                'Recovered originally failed TBs have no known transmitted payload hash. Cross-library matching CRC-valid output is evidence, not comparison with a captured TX reference.',
                'Successful original TBs have an offline decoded hash for exact comparison; raw/decoded data remain private.',
                'All calls use independent CB abort and serial execution: not latency or throughput acceptance.']}
        dump(output/'matrix-summary.json',report)
    finally:
        after={p:sha(p) for p in protected}
        unchanged=after==protected
        dump(output/'original-assets-integrity.json',{'unchanged':unchanged,'sha256_before':protected,'sha256_after':after})
        if not unchanged:raise ValueError('Protected original artifacts changed')
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('capture');p.add_argument('baseline');p.add_argument('--output',required=True)
    p.add_argument('--registry',required=True);p.add_argument('--assets',required=True);a=p.parse_args()
    r=matrix(a.capture,a.baseline,a.output,a.registry,json.loads(Path(a.assets).read_text()))
    print(json.dumps({'status':r['status'],'decoder_calls':r['decoder_calls'],'summary':r['summary_pass_counts_of8']}))
