"""Refined threshold grid following the coarse noisy-LLR comparison.

Uses immutable, previously validated native decoder assets. No RF, owned-host
connection, production writes or payload output. This is not an OFDM/SNR test.
"""
import hashlib
import json
from pathlib import Path
import shlex
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from remote_ops import connect

HERE=ROOT/'audit_resync_20261114/phy/llr_replay'
REGISTRY=json.loads((HERE/'offline-registry.json').read_text())
ROUNDTRIP=json.loads((HERE/'roundtrip-results.json').read_text())
FIXTURES={str(x['mcs']):x['result'] for x in ROUNDTRIP['fixtures'] if x['origin']=='own'}
PLAN={'mcs':[19,20,21], 'sigmas_by_mcs':{'19':[.68,.70,.72,.74,.76,.78], '20':[.66,.68,.70,.72,.74,.76], '21':[.56,.58,.60,.62,.64,.66]},
      'seeds':[2026111601,2026111602,2026111603,2026111604], 'llr_precision_kappa':8,
      'model':'s=sign(valid encoded LLR); y=s+sigma*N(0,1); q=round(8*2*y/sigma^2), clamp int16',
      'scope':'Synthetic binary-input Gaussian decoder exercise, not a physical or OFDM SNR measurement',
      'abort_mode':'shared; independent diagnostic only for divergent outcomes'}

REMOTE=r'''
import array,hashlib,json,math,os,pathlib,random,subprocess,sys,tempfile,time
assert sys.byteorder=='little'
assets=pathlib.Path('/tmp/oai-llr-replay-__l5v8ei')
registry=REGISTRY_VALUE;fixtures=FIXTURES_VALUE;plan=PLAN_VALUE
os.nice(19);os.sched_setaffinity(0,{0})
scratch=pathlib.Path(tempfile.mkdtemp(prefix='oran-noisy-llr-refine-20261116-'));scratch.chmod(0o700)
libraries={'own':assets/'own_snapshot/ran/build-dpdkrf/libldpc.so',
           'vendor':assets/'vendor_snapshot/ran/cmake_targets/ran_build/build/libldpc.so'}
adapters={k:assets/('adapter-'+k) for k in libraries}
flags=set(pathlib.Path('/proc/cpuinfo').read_text().split('flags',1)[1].splitlines()[0].split())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
protected={}
for k in libraries:
 assert sha(libraries[k])==registry['adapters'][k]['library_sha256']
 assert sha(adapters[k])==registry['adapters'][k]['adapter_sha256']
 assert set(registry['adapters'][k]['required_cpu_flags'])<=flags
 for p in (libraries[k],adapters[k]):protected[str(p)]=sha(p)
result={'plan':plan,'scratch':str(scratch),'started_unix':time.time(),'vectors':[],
        'registered_assets':registry,'affinity':sorted(os.sched_getaffinity(0)),
        'nice':os.getpriority(os.PRIO_PROCESS,0)}
env=dict(os.environ,DPDKRF_LDPC_INPUT_SHIFT='0')
def decode(kind,parameters,payload,expected,mode='shared'):
 proc=subprocess.run([str(adapters[kind]),str(libraries[kind]),str(parameters),str(payload),mode],
                     capture_output=True,text=True,timeout=15,env=env)
 lines=[x for x in proc.stdout.splitlines() if x.startswith('{')]
 assert proc.returncode==0 and len(lines)==1,(kind,proc.returncode,proc.stderr[:1000])
 r=json.loads(lines[0]);assert r['input_sha256']==sha(payload) and r['input_unchanged'] is True
 assert not r['accepted'] or (r['tb_crc_ok'] and not r['zero_pdu_rejected'] and r['output_sha256']==expected)
 return r
for mcs in plan['mcs']:
 prefix=assets/('nonzero-own-'+str(mcs));original=prefix.with_suffix('.llr16');parameters=prefix.with_suffix('.txt')
 fixture=fixtures[str(mcs)];assert sha(original)==fixture['input_sha256']
 protected[str(original)]=sha(original);protected[str(parameters)]=sha(parameters)
 header=parameters.read_text().splitlines()[0].split()
 assert header[0]=='OAI_LLR_RV0_V1' and int(header[1])==235872 and int(header[2])==fixture['A'] and int(header[10])==mcs
 source=array.array('h');source.frombytes(original.read_bytes());assert len(source)==235872 and set(source)=={-32,32}
 for sigma in plan['sigmas_by_mcs'][str(mcs)]:
  for seed in plan['seeds']:
   rng=random.Random(seed);scale=2*plan['llr_precision_kappa']/sigma**2
   values=array.array('h',(max(-32768,min(32767,round(scale*((1 if x>0 else -1)+sigma*rng.gauss(0,1))))) for x in source))
   path=scratch/(f'm{mcs}-sigma{sigma:.2f}-seed{seed}.llr16');path.write_bytes(values.tobytes());path.chmod(0o600)
   full={kind:decode(kind,parameters,path,fixture['expected_output_sha256']) for kind in libraries}
   changed=[i for i,(a,b) in enumerate(zip(full['own']['segments'],full['vendor']['segments']))
            if a['kernel_calls'] and b['kernel_calls'] and a['packed8_sha256']!=b['packed8_sha256']]
   divergent=any(full['own'][k]!=full['vendor'][k] for k in ('accepted','tb_crc_ok','zero_pdu_rejected'))
   item={'mcs':mcs,'A':fixture['A'],'G':len(source),'sigma':sigma,'seed':seed,'llr_sha256':sha(path),
         'llr_min':min(values),'llr_max':max(values),'zero_fraction':values.count(0)/len(values),
         'sign_error_fraction':sum((a>0)!=(b>0) for a,b in zip(values,source) if a)/len(values),
         'outcome_diverged':divergent,'executed_packed8_differences':changed,'decoders':{}}
   for kind,r in full.items():
    item['decoders'][kind]={k:r[k] for k in ('accepted','tb_crc_ok','zero_pdu_rejected','processed_segments','input_unchanged')}
    item['decoders'][kind]['successful_segments']=sum(bool(s['crc_ok']) for s in r['segments'])
    item['decoders'][kind]['iterations']=[s['iterations'] for s in r['segments']]
   if divergent or changed:
    item['independent_diagnostic']={kind:decode(kind,parameters,path,fixture['expected_output_sha256'],'independent') for kind in libraries}
   result['vectors'].append(item)
   (scratch/'partial-result.json').write_text(json.dumps(result))
result['protected_inputs_unchanged']=all(sha(pathlib.Path(p))==h for p,h in protected.items())
assert result['protected_inputs_unchanged']
result['protected_sha256']=protected;result['ended_unix']=time.time()
result['total_vectors']=len(result['vectors']);assert result['total_vectors']==72
result['outcome_divergences']=sum(x['outcome_diverged'] for x in result['vectors'])
result['packed8_divergences']=sum(bool(x['executed_packed8_differences']) for x in result['vectors'])
result['summary']=[{'mcs':m,'sigma':s,**{k:sum(x['decoders'][k]['accepted'] for x in result['vectors'] if x['mcs']==m and x['sigma']==s) for k in libraries}}
                   for m in plan['mcs'] for s in plan['sigmas_by_mcs'][str(m)]]
(scratch/'result.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result))
'''

def main():
    output=Path(__file__).with_name('noisy-decoder-refinement-20261116.json')
    assert not output.exists(),'Do not overwrite an experiment'
    code=REMOTE.replace('REGISTRY_VALUE',repr(REGISTRY)).replace('FIXTURES_VALUE',repr(FIXTURES)).replace('PLAN_VALUE',repr(PLAN))
    compile(code,'<remote-noisy-llr>','exec')
    client=connect('vendor_gnb')
    record={'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'plan':PLAN,'RF_started':False,'owned_hosts_connected':False}
    try:
        _,out,err=client.exec_command('python3 -c '+shlex.quote(code),timeout=600)
        raw=out.read().decode();error=err.read().decode();status=out.channel.recv_exit_status()
        record.update(exit=status,stderr=error)
        if status==0:record.update(json.loads(raw))
        else:record['stdout']=raw
    finally:
        client.close();output.write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in record.items() if k in ('exit','stderr','scratch','total_vectors','outcome_divergences','packed8_divergences','summary','protected_inputs_unchanged')}))
    if record.get('exit')!=0:raise SystemExit(1)

if __name__=='__main__':main()
