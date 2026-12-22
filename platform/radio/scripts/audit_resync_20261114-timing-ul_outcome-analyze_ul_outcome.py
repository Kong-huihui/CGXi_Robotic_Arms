"""Read-only complete cold-export parser. Counts are process lifetime, not a TCP-window estimate."""
import argparse, collections, hashlib, json, re
from pathlib import Path
PREFIX='OAI_UL_OUTCOME_'
INIT='OAI_UL_OUTCOME_INIT schema=1 enabled=1 warmup_calls=5000 failure_limit=100 success_phase_limit=40 export=atexit'
def check(ok,message):
    if not ok:raise ValueError(message)
def fields(text):
    d={}
    for token in text.split():
        check(token.count('=')==1,'malformed key/value');k,v=token.split('=')
        check(k not in d,'duplicate field');d[k]=v
    return d
def integers(d,names):
    for name in names:
        check(name in d and re.fullmatch(r'-?\d+',d[name]) is not None,'invalid integer '+name);d[name]=int(d[name])
    return d
def parse(text):
    records=[]
    for line in text.splitlines(keepends=True):
        if PREFIX not in line:continue
        check(line.endswith('\n'),'partial diagnostic line')
        clean=line[line.index(PREFIX):].rstrip('\r\n');records.append(clean)
    init=[x for x in records if x.startswith(PREFIX+'INIT ')]
    check(init==[INIT],'exactly one matching INIT required')
    finals=[fields(x.split(' ',1)[1]) for x in records if x.startswith(PREFIX+'FINAL ')]
    check(len(finals)==1,'exactly one FINAL required');f=finals[0]
    fk={'schema','calls','invalid','warmup_calls','failures_saved','successes_saved','scope'}
    check(set(f)==fk,'FINAL fields differ');integers(f,fk-{'scope'})
    check(f['schema']==1 and f['warmup_calls']==5000 and f['scope']=='shutdown_snapshot','FINAL schema differs')
    check(0<=f['invalid']<=f['calls'] and 0<=f['failures_saved']<=100 and 0<=f['successes_saved']<=40,'FINAL bounds')
    buckets={};samples=[]
    for line in records:
        if line.startswith(PREFIX+'BUCKET '):
            d=fields(line.split(' ',1)[1]);check(set(d)=={'window','parity','slot','round','ok','fail','dtx'},'BUCKET fields differ')
            integers(d,set(d)-{'window'});key=tuple(d[k] for k in ('window','parity','slot','round'))
            check(d['window'] in ('all','after5000') and d['parity'] in (0,1) and 0<=d['slot']<20 and 0<=d['round']<4,'BUCKET identity bounds')
            check(d['ok']>=0 and d['fail']>=0 and 0<=d['dtx']<=d['fail'],'BUCKET outcome bounds');check(key not in buckets,'duplicate BUCKET');buckets[key]=d
        elif line.startswith(PREFIX+'SAMPLE '):
            d=fields(line.split(' ',1)[1]);required={'kind','call','f','s','rnti','pid','round','pass','dtx','cqi','rssi','mcs','rb_start','rb_size','tbs_bytes','start','len','dmrs','k2','tda','grant_f','grant_s'}
            check(set(d)==required,'SAMPLE fields differ');integers(d,required-{'kind'})
            check(d['kind'] in ('fail','success_phase') and 5000<d['call']<=f['calls'],'SAMPLE kind/call')
            check(0<=d['f']<1024 and 0<=d['s']<20 and 0<=d['round']<4,'SAMPLE phase')
            check(d['pass']==(1 if d['kind']=='success_phase' else 0) and d['dtx'] in (0,1) and (not d['dtx'] or not d['pass']),'SAMPLE outcome')
            samples.append(d)
        else:check(line==INIT or line.startswith(PREFIX+'FINAL '),'unknown diagnostic record')
    failure=[x for x in samples if x['kind']=='fail'];success=[x for x in samples if x['kind']=='success_phase']
    check(len(failure)==f['failures_saved'] and len(success)==f['successes_saved'],'saved sample count differs')
    check(len({(x['f']%2,x['s']) for x in success})==len(success),'duplicate success phase')
    check(len({x['call'] for x in samples})==len(samples),'duplicate saved callback')
    total=sum(x['ok']+x['fail'] for x in buckets.values() if x['window']=='all')
    # Atomic exit snapshot can overlap a final callback: do not force equality
    # as a causal assumption; explicitly record whether it closed exactly.
    windows={}
    for window in ('all','after5000'):
        rows=[x for x in buckets.values() if x['window']==window];phase=[]
        for parity in (0,1):
            for slot in range(20):
                r=[x for x in rows if x['parity']==parity and x['slot']==slot and x['round']==0]
                ok=sum(x['ok'] for x in r);fail=sum(x['fail'] for x in r);dtx=sum(x['dtx'] for x in r)
                if ok+fail:phase.append({'parity':parity,'slot':slot,'round':0,'ok':ok,'fail':fail,'dtx':dtx,'fail_fraction':fail/(ok+fail)})
        windows[window]={'calls':sum(x['ok']+x['fail'] for x in rows),'ok':sum(x['ok'] for x in rows),'fail':sum(x['fail'] for x in rows),'dtx':sum(x['dtx'] for x in rows),'round0_phase':phase}
    def groups(selected,keys):
        c=collections.Counter(tuple(x[k] for k in keys) for x in selected)
        return [{**dict(zip(keys,key)),'count':value} for key,value in sorted(c.items(),key=lambda kv:(-kv[1],kv[0]))]
    for x in samples:x['parity']=x['f']%2
    mismatches=[x for x in samples if (x['f'],x['s'])!=(x['grant_f'],x['grant_s'])]
    return {'valid_complete_export':True,'runtime_provenance':'Must be separately verified by the live case gate and final-only gate; this parser checks exported records only','scope':'process cumulative; after5000 is a callback threshold, not actual TCP time','final':f,'bucket_total_matches_final':total==f['calls']-f['invalid'],'snapshot_discrepancy':total-(f['calls']-f['invalid']),
            'windows':windows,'bounded_failure_sample_groups':groups(failure,['parity','s','round','mcs','rb_start','rb_size','tda','start','len']),
            'success_phase_samples':success,'sample_scheduled_receive_identity_mismatches':mismatches,
            'hypothesis':{'description':'odd SFN slot19 first-transmission failures concentrated in RB139..272 after PRACH reservation',
                'bounded_failure_samples_matching':sum(x['parity']==1 and x['s']==19 and x['round']==0 and x['rb_start']==139 and x['rb_size']==134 for x in failure),
                'bounded_failure_samples_total':len(failure),
                'all_failure_RB_distribution_known':False},
            'limitations':['No payload is read','A bounded first100 failure sample is not the full RB distribution','Absent bucket means zero only within this complete parsed export','No timestamp or radio deadline inferred; grant_f/s mismatches are reported, not silently discarded','Shutdown fields are independent atomic snapshots; closure is reported separately']}
def main():
    p=argparse.ArgumentParser();p.add_argument('log',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    data=a.log.read_bytes();result=parse(data.decode('utf-8',errors='strict'));result.update(log=str(a.log.resolve()),log_sha256=hashlib.sha256(data).hexdigest())
    a.output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps({'output':str(a.output),'final':result['final'],'closure':result['bucket_total_matches_final'],'hypothesis':result['hypothesis']}))
if __name__=='__main__':main()
