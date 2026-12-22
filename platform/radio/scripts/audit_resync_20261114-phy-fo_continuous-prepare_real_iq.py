from pathlib import Path
import hashlib,json
import numpy as np
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
p=HERE/'private/iq';p.mkdir(parents=True,exist_ok=True)
src=ROOT/'private_snapshots/recent/syncdiag188/ue/rx_sync_iq.c16'
x=np.fromfile(src,dtype='<i2').reshape(-1,2)
n=61440;v=x[:len(x)//n*n].reshape(-1,n,2).astype(float)
energies=np.mean(np.sum(v*v,axis=2),axis=1);start=int(energies.argmax())*n
items=[]
for name,data,origin in [('real-sync188-61440',x[start:start+n],{'file':str(src.relative_to(ROOT)),'offset':start}),
                        ('real-sync188-4096',x[start:start+4096],{'file':str(src.relative_to(ROOT)),'offset':start})]:
 data.astype('<i2').tofile(p/(name+'.iq16'))
 items.append(dict(name=name,complex_samples=len(data),origin=origin,peak_component=int(abs(data.astype(int)).max()),component_rms=float(np.sqrt(np.mean(data.astype(float)**2))),sha256=hashlib.sha256((p/(name+'.iq16')).read_bytes()).hexdigest()))
src2=ROOT/'private_snapshots/recent/capture194/ue/prach-tx-capture/write-00-input.iq16'
data=np.fromfile(src2,dtype='<i2').reshape(-1,2)
data.tofile(p/'real-UL194-61440.iq16')
items.append(dict(name='real-UL194-61440',complex_samples=len(data),origin={'file':str(src2.relative_to(ROOT)),'offset':0},peak_component=int(abs(data.astype(int)).max()),sha256=hashlib.sha256(src2.read_bytes()).hexdigest()))
for n in [4096,61440]:
 data=np.zeros((n,2),dtype='<i2');data[:,0]=16384;name='tone-'+str(n);data.tofile(p/(name+'.iq16'))
 items.append(dict(name=name,complex_samples=n,origin='synthetic pure real Q14 reference',sha256=hashlib.sha256((p/(name+'.iq16')).read_bytes()).hexdigest()))
(HERE/'real-iq-inputs.json').write_text(json.dumps({'items':items,'raw_source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'warning':'Offline mathematical rotation only; no real PDSCH LLR/CRC replay or RF EVM measurement.'},indent=2)+'\n')
print(json.dumps(items,indent=2))
