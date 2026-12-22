"""Validate exported private UE adapter capture, without touching RF or hosts."""
from pathlib import Path
import argparse,hashlib,json
from array import array
import math,sys

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def analyze(folder):
    folder=Path(folder);completion=json.loads((folder/'capture-completion.json').read_text())
    count=completion['records_exported'];assert type(count) is int and 0<=count<=16
    assert completion['schema']==1 and completion['max_records']==16 and completion['export_at_normal_exit'] is True
    assert completion['complete']==(count==16)
    rows=[];epochs=set()
    for i in range(count):
        meta=folder/f'write-{i:02d}.json';r=json.loads(meta.read_text())
        assert r['schema']==1 and r['kind']=='ue_adapter_write' and r['id']==i and r['cc']==1 and r['antenna']==0
        n=r['complex_samples'];assert type(n) is int and 0<n<=65536
        assert r['copied_after_lower_return'] is True and r['nic_or_airtime_proven'] is False
        assert type(r['hardware_timestamp']) is int and type(r['oai_timestamp']) is int
        epochs.add(r['hardware_timestamp']-r['oai_timestamp'])
        paths=[folder/f'write-{i:02d}-{x}.iq16' for x in ('input','scaled')]
        assert all(x.stat().st_size==n*4 for x in paths)
        source,scaled=[array('h',x.read_bytes()) for x in paths]
        if sys.byteorder!='little':source.byteswap();scaled.byteswap()
        expected=array('h',(max(-32768,min(32767,int(x)*16)) for x in source))
        assert scaled==expected,'Scaled data differs from exact current adapter operation'
        nonzero=[j for j in range(n) if source[2*j] or source[2*j+1]]
        assert nonzero,'Nonzero-only capture contains zero write'
        runs=[];start=last=nonzero[0]
        for j in nonzero[1:]:
            if j!=last+1:runs.append([start,last+1]);start=j
            last=j
        runs.append([start,last+1])
        row=dict(r,meta_sha256=sha(meta),input_sha256=sha(paths[0]),scaled_sha256=sha(paths[1]),
                 input_peak=max(abs(x) for x in source),scaled_peak=max(abs(x) for x in scaled),
                 input_rms=math.sqrt(sum(x*x for x in source)/len(source)),
                 nonzero_complex_samples=int(len(nonzero)),first_nonzero_complex=int(nonzero[0]),last_nonzero_complex=int(nonzero[-1]),
                 clipped_components=sum(x*16>32767 or x*16<-32768 for x in source),
                 nonzero_runs=len(runs),first_nonzero_runs=runs[:12],
                 lower_full_write_return=(r['lower_return']==n),exact_times16_saturation=True,
                 expected_physical_sample_start_if_delay1473=r['hardware_timestamp']-1473)
        rows.append(row)
    assert len(list(folder.glob('write-*.json')))==count,'Unregistered extra/stale records'
    return {'schema':1,'folder':str(folder),'complete':completion['complete'],'records_exported':count,'epoch_offsets':sorted(epochs),
            'same_epoch_all_records':len(epochs)<=1,'records':rows,
            'scope':'Actual host adapter input/output copied after lower return. Exact scaling checked. No NIC delivery or RF/PRACH identity proof.'}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder');p.add_argument('--output');a=p.parse_args();d=analyze(a.folder)
    if a.output:Path(a.output).write_text(json.dumps(d,indent=2)+'\n')
    print(json.dumps({k:d[k] for k in ['complete','records_exported','epoch_offsets','same_epoch_all_records']},indent=2))
