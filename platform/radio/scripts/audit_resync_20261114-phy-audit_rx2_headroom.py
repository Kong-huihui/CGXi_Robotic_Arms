"""Read-only, offline input-range audit. Broadcast IQ is not full-load proof."""
from pathlib import Path
import hashlib, json, re
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).with_name('rx2-headroom-samples-20261116.json')
rows=[]
for case in ('iqpost184','iqnew186'):
    directory=ROOT/'private_snapshots/iq_current'/case/'ue'
    validity=np.fromfile(directory/'packet-validity.u8',dtype=np.uint8)
    assert len(validity)==5120 and np.all(validity==1)
    for channel in (0,1):
        path=directory/f'rx-channel-{channel}.iq16'
        values=np.fromfile(path,dtype='<i2').astype(np.int32)
        assert values.size==2*4915200
        absvals=np.abs(values)
        rows.append({'case':case,'channel':channel,'input_domain':'unscaled lower IQ',
                     'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                     'complex_samples':values.size//2,'max_abs_component':int(absvals.max()),
                     'abs_component_percentiles':dict(zip(('50','99','99.9','99.99'),map(float,np.percentile(absvals,[50,99,99.9,99.99])))),
                     'proposed_business_raw_x4_peak':int(absvals.max()*4),
                     'proposed_sync_raw_x8_peak':int(absvals.max()*8),
                     'business_x4_would_clip_components':int(np.count_nonzero((values*4>32767)|(values*4< -32768))),
                     'sync_x8_would_clip_components':int(np.count_nonzero((values*8>32767)|(values*8< -32768)))})
path=ROOT/'private_snapshots/recent/syncdiag188/ue/rx_sync_iq.c16'
values=np.fromfile(path,dtype='<i2').astype(np.int32)
assert values.size==2*2457600
rows.append({'case':'syncdiag188','channel':0,'input_domain':'actual OAI sync input already raw x2 (RX1)',
             'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'complex_samples':values.size//2,
             'max_abs_component':int(np.abs(values).max()),
             'proposed_business_x2_would_clip_components':int(np.count_nonzero((values*2>32767)|(values*2< -32768))),
             'proposed_sync_x4_would_clip_components':int(np.count_nonzero((values*4>32767)|(values*4< -32768))),
             'proposed_sync_peak':int(np.abs(values).max()*4)})
text=(ROOT/'private_snapshots/recent/amp197/ue/radio.log').read_text(errors='replace')
peaks=[tuple(map(int,m)) for m in re.findall(r'DPDKRF_UE_SYNC_IQ_GAIN.*?clipped_components=(\d+).*?peak_input=(\d+) peak_output=(\d+)',text)]
result={'schema':1,'scope':'Only recorded acquisition/broadcast data; no full-band PDSCH or active UL self-leakage headroom guarantee',
        'input_rows':rows,'amp197_sync_private_records':{'count':len(peaks),'max_input_peak':max(p[1] for p in peaks),
         'max_output_peak':max(p[2] for p in peaks),'clipped_components_sum':sum(p[0] for p in peaks)},
        'rf_snr_change_from_proposed_scaling_db':0,
        'limitations':['No fixed-point FFT/channel-estimation replay for full PDSCH at proposed RX2.',
                       'Component range at adapter input does not bound internal FFT or channel-estimation arithmetic.',
                       'Only stronger numerical representation, not more independent RF information or RF power.']}
OUT.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({'output':str(OUT),'rows':len(rows),'max_unscaled_ch0_peak':max(r['max_abs_component'] for r in rows if r['input_domain']=='unscaled lower IQ' and r['channel']==0),'all_sample_input_clips_zero':all(r.get('business_x4_would_clip_components',0)==0 and r.get('sync_x8_would_clip_components',0)==0 for r in rows)}))
