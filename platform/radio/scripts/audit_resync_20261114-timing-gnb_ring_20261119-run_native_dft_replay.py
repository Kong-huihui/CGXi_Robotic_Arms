"""Actual installed gNB FFT on privately recorded UL symbols; offline only."""
from pathlib import Path
import hashlib,json,shlex,sys
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'private_snapshots/analysis_lib')]
import numpy as np
from remote_ops import connect,run
BASE=Path(__file__).resolve().parent
D=ROOT/'private_snapshots/gnb_ring_20261119/ring243'
m=json.loads((D/'manifest.json').read_text())
blocks=[];meta=[]
for r in m['records']:
    b=(D/r['file']).read_bytes();assert hashlib.sha256(b).hexdigest()==r['sha256']
    x=np.frombuffer(b,dtype='<i2').reshape(-1,2);hw=r['hardware_sample_start']
    for absolute_slot in range(hw//61440,(hw+len(x))//61440+2):
        s=absolute_slot%20
        if s not in (7,8,9,17,18):continue # exclude unknown odd-frame PRACH RB shift
        l=12;cp=288;at=absolute_slot*61440-1600+64+l*4384+cp-36-hw
        if at<0 or at+4096>len(x):continue
        blocks.append(x[at:at+4096]);meta.append({'capture':r['index'],'slot':s,'symbol':l,'offset':at})
array=np.stack(blocks);inp=D/'fft-input.iq';inp.write_bytes(array.tobytes())
remote='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/offline-dft-ring243'
lib='/home/yuzhuo/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/libdfts.so'
idle="from pathlib import Path; assert not any(p.read_text().strip() in ('nr-softmodem','nr-uesoftmodem') for p in Path('/proc').glob('[0-9]*/comm')), 'RF active'"
r=run('gnb','python3 -c '+shlex.quote(idle)+' && mkdir -m 700 -p '+shlex.quote(remote),30);assert r['exit']==0,r
c=connect('gnb')
try:
    with c.open_sftp() as sf:
        sf.put(str(BASE/'native_dft_replay.c'),remote+'/replay.c');sf.put(str(inp),remote+'/input.iq')
        src='/home/yuzhuo/fix_oran/hardware_migration_20261113/ran/radio/DPDKRF/dpdkrf_oai.c'
        sf.get(src,str(D.parent/'current-gnb-adapter.c'))
finally:c.close()
r=run('gnb','cc -O2 -Wl,--export-dynamic '+remote+'/replay.c -o '+remote+'/replay -ldl -Wl,--no-as-needed -lm && sha256sum '+lib+' && timeout 30 '+remote+'/replay '+lib+' '+remote+'/input.iq '+remote+'/output.iq',45)
assert r['exit']==0,r
c=connect('gnb')
try:
    with c.open_sftp() as sf:sf.get(remote+'/output.iq',str(D/'fft-output.iq'))
finally:c.close()
y=np.frombuffer((D/'fft-output.iq').read_bytes(),dtype='<i2').reshape(len(blocks),5,4096,2).astype(float)
y=y[:,:,:,0]+1j*y[:,:,:,1]
x=array[:,:,0].astype(float)+1j*array[:,:,1]
ideal=np.fft.fft(x,axis=1)/64
rows=[]
for j,info in enumerate(meta):
    phase=2*np.pi*((3350820000*(64+12*4384+288+(info['slot']%2)*61440)/122880000)%1)
    # Same physical RB range. Supplier cal_amp averages only N_RB*12 int16
    # components (half the complex allocation); fixed-point rotations differ
    # slightly here, so report this as a proxy, not bit-exact supplier logging.
    bins=2458+np.arange(135*12)
    row={**info,'raw_time_peak':int(np.max(abs(array[j].astype(int)))),'gains':[]}
    for shift in range(5):
        z=y[j,shift,bins]/(1<<shift);ref=ideal[j,bins]
        rotated=y[j,shift,bins]*np.exp(1j*phase)*np.exp(2j*np.pi*bins*36/4096)
        components=np.stack((rotated.real,rotated.imag),axis=1).ravel()
        row['gains'].append({'shift':shift,'native_fft_complex_rms':float(np.sqrt(np.mean(abs(y[j,shift,bins])**2))),
            'mean_abs_half_components_proxy':float(np.mean(abs(components[:135*12]))),
            'relative_fft_error_power':float(np.mean(abs(z-ref)**2)/np.mean(abs(ref)**2)),
            'least_squares_scale_to_unnormalized_fft':float(abs(np.vdot(np.fft.fft(x[j])[bins],y[j,shift,bins])/np.vdot(np.fft.fft(x[j])[bins],np.fft.fft(x[j])[bins]))),
            'fft_output_peak':int(max(abs(y[j,shift].real).max(),abs(y[j,shift].imag).max()))})
    rows.append(row)
report={'scope':__doc__,'run':r,'input_sha256':hashlib.sha256(inp.read_bytes()).hexdigest(),
    'output_sha256':hashlib.sha256((D/'fft-output.iq').read_bytes()).hexdigest(),'symbols':len(rows),
    'limitations':['Recorded snapshots are not aligned to individual CRC outcomes','cal_amp proxy includes floating rotations and no exact native resource extraction','No calibrated RF amplitude or EVM claim'],
    'summary_by_shift':[{k:float(np.median([q['gains'][i][k] for q in rows])) for k in rows[0]['gains'][i]} for i in range(5)],'records':rows}
(BASE/'native-dft-replay-result.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:report[k] for k in ('symbols','summary_by_shift')},indent=2))
