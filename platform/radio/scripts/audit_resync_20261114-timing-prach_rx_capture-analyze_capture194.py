"""Independent local timestamp/energy audit; no radio/network operations."""
from pathlib import Path
import array
import hashlib
import json
import math
import re
import statistics
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
P=ROOT/'private_snapshots/recent/capture194/gnb'
meta=json.loads((P/'gnb-rx-40ms.json').read_text())
manifest=json.loads((P/'manifest.json').read_text())
raw=(P/'gnb-rx-40ms.iq16').read_bytes()
samples=array.array('h');samples.frombytes(raw)
assert sys.byteorder=='little'
assert meta['schema']==1 and meta['status']=='complete' and not meta['error']
assert meta['format']=='int16_le_iq_ch0' and meta['sample_rate']==122880000
assert len(raw)==meta['data_bytes']==19660800 and meta['requested_samples']==4915200
assert len(meta['records'])==meta['records_expected']==80
assert meta['requested_start_relative']==3072000000
rows=meta['records']
for i,r in enumerate(rows):
    assert r['call']==50001+i and r['nsamps']==61440 and r['output_sample_offset']==i*61440
    assert r['relative_timestamp']==3072000000+i*61440
    assert r['raw_timestamp']==meta['origin']+r['relative_timestamp']
    if i: assert r['monotonic_ns']>rows[i-1]['monotonic_ns']
runtime=manifest['prach_capture']
assert runtime['case']=='capture194' and runtime['role']=='gnb' and runtime['runtime_verified'] is True
adapter='/home/yuzhuo/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/liboai_dpdkrfdevif.so'
expected='7dbf92ede81c3320d7588bda983b492e0063a12ed166500afbb7568c5f644797'
assert manifest['files'][adapter]==runtime['files'][adapter]==manifest['mapped_libraries'][adapter]==expected
assert runtime['environment']['DPDKRF_GNB_RX_CAPTURE']=='1'
assert 'DPDKRF_IQ_DIAGNOSTICS' not in manifest['env']
slot_stats=[]
for i,r in enumerate(rows):
    block=samples[i*122880:(i+1)*122880]
    rms=math.sqrt(sum(v*v for v in block)/len(block))
    phase=r['relative_timestamp']%1228800
    row={'record':i,'call':r['call'],'sfn':(r['relative_timestamp']//1228800)%1024,
         'unwrapped_frame':r['relative_timestamp']//1228800,'slot':phase//61440,
         'relative_timestamp':r['relative_timestamp'],'raw_timestamp':r['raw_timestamp'],
         'component_rms':rms,'peak_component':max(abs(v) for v in block)}
    if rms>5:
        energies=[sum(v*v for v in block[j*2:(j+32)*2])/64 for j in range(0,61440,32)]
        groups=[]
        for j,e in enumerate(energies):
            if e>100:
                if not groups or j>groups[-1][-1]+1: groups.append([j])
                else: groups[-1].append(j)
        row['regions_rms_above_10_at_32_sample_resolution']=[
            {'start':g[0]*32,'end_exclusive':(g[-1]+1)*32} for g in groups]
    slot_stats.append(row)
diff=[(b['monotonic_ns']-a['monotonic_ns'])/1000 for a,b in zip(rows,rows[1:])]
text=(P/'radio.log').read_text(errors='replace')
sn_times=[(int(m[1])*256-meta['origin'])/122880000 for m in re.finditer(r'cur=(\d+);',text)]
offset_times=[(int(m[1])-meta['origin'])/122880000 for m in re.finditer(r'error: timestamp \((\d+)\)',text)]
pss_path=ROOT/'audit_resync_20261114/phy/prach_replay/capture194-gnb-psssss.json'
result={
 'scope':'Local independent geometry and energy audit, not same-event UE-to-NIC-to-RF proof',
 'files_sha256':{n:hashlib.sha256((P/n).read_bytes()).hexdigest() for n in ['gnb-rx-40ms.json','gnb-rx-40ms.iq16','manifest.json','radio.log']},
 'validation':{'complete_export':True,'bytes_exact':True,'80_records_contiguous':True,'epoch_constant':True,
               'runtime_candidate_bound':True,'periodic_iq_diag_disabled':True,'raw_packet_freshness_proven':False},
 'origin':meta['origin'],'sample_rate':meta['sample_rate'],'frequency':meta['rx_frequency'],
 'first_raw_timestamp':rows[0]['raw_timestamp'],'last_raw_end_exclusive':rows[-1]['raw_timestamp']+61440,
 'window_relative_seconds':[25,25.04],'sfn_range':[452,455],
 'frame_label_correction':'Earlier informal manually entered250/252 was wrong:25s is2500 NR10msframes, SFN452/454. All phase labels here derive from recorded sample timestamps.',
 'read_interval_us':{'min':min(diff),'median':statistics.median(diff),'max':max(diff),'count':len(diff)},
 'strong_slots':[r for r in slot_stats if r['component_rms']>5],
 'quiet_slot_rms_range':[min(r['component_rms'] for r in slot_stats if r['component_rms']<=5),max(r['component_rms'] for r in slot_stats if r['component_rms']<=5)],
 'quiet_slots':sum(r['component_rms']<=5 for r in slot_stats),
 'all_slots':slot_stats,
 'capture_window_printed_transport_errors':{'sn_events':sum(25<=t<25.04 for t in sn_times),'negative_writer_offsets':sum(25<=t<25.04 for t in offset_times)},
 'interpretation':[
  'Two energetic read windows are SFN452.slot0 and454.slot0, separated by20ms; every other slot, including configured odd-frame slot19, is near noise.',
  'At32-sample energy-bin resolution both shapes occupy[0,4448) and[8832,52672), matching ordinary NR OFDM symbol0 andsymbols2..11. This is not the expected short PRACH CP+four4096-sample repetitions.',
  'PHY independent PSS/SSS correlation identifies PCI0 downlink with near-unity coherence. Therefore the slot0-energy observation does not support late PRACH. It is compatible with gNB downlink leakage or loopback; those physical mechanisms are not distinguished by this capture.',
  'Timestamps prove host read continuity, not FPGA RX sample freshness. Printed-error absence is censored log evidence, not a packet-loss proof.',
  'UE first16 capture does not overlap gNB25s window. Template matching across windows does not establish the same transmission event.',
 ],
 'phy_identity_evidence':str(pss_path.relative_to(ROOT)) if pss_path.exists() else None,
}
(HERE/'capture194-timing-energy.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:result[k] for k in ['validation','sfn_range','read_interval_us','strong_slots','quiet_slot_rms_range','capture_window_printed_transport_errors']},indent=2))
