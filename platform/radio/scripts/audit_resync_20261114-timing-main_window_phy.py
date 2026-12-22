"""Read-only local main-window PHY/MAC summary with explicit radio cases.

No HARQ chain correlation, remote access, source modification or alias/symlink
creation. CRC records use their logged timestamps. Untimestamped MAC counters
are summarized separately only when their explicit SFN has consistent nearby
timestamped GNB_MAC anchors; these are radio-frame estimates, not event times.
"""
from pathlib import Path
import argparse,bisect,collections,hashlib,json,math,re,statistics,sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'audit_harq_link'))
from compact_case_metrics import transport_delta
OUT=Path(__file__).resolve().parent/'main_window_phy'
ANSI=re.compile(r'\x1b\[[0-9;]*m')
FIELDS=re.compile(r'(\w+)=([^\s]+)')

def need(ok,why):
    if not ok:raise ValueError(why)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def load(path):return json.loads(path.read_text(encoding='utf-8'))
def stats(x):
    x=sorted(x)
    return {'n':len(x),'min':x[0],'median':statistics.median(x),'p90':x[int(.9*(len(x)-1))],'max':x[-1]} if x else {'n':0}

def time_window(result,client,outcome):
    test=client['start']['test_start'];rx=result['receiver'];epoch=client['start']['timestamp']['timesecs']
    need(result['protocol']=='TCP' and result.get('full_window') is True and not result.get('error'),'Completed TCP window required')
    need(test['protocol']=='TCP' and test['duration']==result['requested_seconds'] and test['num_streams']==result['streams'] and test.get('omit')==0,'Client/result metadata differ')
    need(type(epoch) is int and rx['end']>rx['start'] and abs(rx['end']-rx['start']-rx['seconds'])<.05,'Invalid receiver timing')
    offsets={};uncertainties={}
    for role in ('gnb','ue'):
        calibration=outcome['pre_rf_clock_calibration'][role];s=calibration['selected']
        need(s in calibration['samples'] and 0<=s['round_trip_seconds']<=1,'Invalid pre-RF clock calibration')
        offsets[role]=s['host_ahead_seconds'];uncertainties[role]=s['round_trip_seconds']/2
    t=epoch-offsets['ue'];u=uncertainties['ue']
    need(result['started_unix']-1-u<=t<=result['started_unix']+10+u,'Client wall time is not aligned with this measurement')
    start=[t+rx['start']-u,t+1+rx['start']+u];end=[t+rx['end']-u,t+1+rx['end']+u]
    return {'start_interval_local_unix':start,'end_interval_local_unix':end,'definite_window':[start[1],end[0]],
            'possible_window':[start[0],end[1]],'client_timestamp_resolution_seconds':1,
            'receiver_seconds':rx['seconds'],'command_started_unix':result['started_unix'],
            'host_clock_offsets':offsets,'clock_half_RTT_uncertainty_seconds':uncertainties,
            'scope':'Static pre-RF host clock alignment; HARQ wall_ns is monotonic_raw plus TU initialization base. Long-run clock drift is not silently corrected.'}

def parse(path,role):
    events=[];statuses=[];mac=[];diag=collections.Counter();block=None
    with path.open('rb') as f:
        for number,rawline in enumerate(f,1):
            if not rawline.endswith(b'\n'):diag['partial_final_line_ignored']+=1;continue
            line=ANSI.sub('',rawline.decode('utf-8',errors='replace')).strip()
            marker='HARQ_LINK_STATUS ' if 'HARQ_LINK_STATUS ' in line else 'HARQ_LINK ' if 'HARQ_LINK ' in line else None
            if marker:
                payload=line.split(marker,1)[1];pairs=FIELDS.findall(payload)
                if len({k for k,v in pairs})!=len(pairs):diag['duplicate_trace_fields_ignored']+=1;continue
                row={k:int(v) if re.fullmatch(r'-?\d+',v) else v for k,v in pairs};row['line']=number
                if marker=='HARQ_LINK_STATUS ':statuses.append(row)
                elif all(type(row.get(k)) is int for k in ('tag','wall_ns','mono_ns','f','s','seq')):events.append(row)
                else:diag['missing_trace_fields_ignored']+=1
            if role=='gnb':
                match=re.search(r'\[NR_MAC\] Frame\.Slot (\d+)\.(\d+)',line)
                if match:block={'frame':int(match[1]),'slot':int(match[2]),'header_line':number}
                if 'OAI_MAC_RATE_DIAG ' in line:
                    if block is None:diag['MAC_without_frame_header_ignored']+=1;continue
                    pairs=FIELDS.findall(line.split('OAI_MAC_RATE_DIAG ',1)[1]);values=dict(pairs)
                    keys=('new_pdsch','retx_pdsch','new_rb','retx_rb','tbs_bytes','rlc_pdu_bytes','rlc_pdus','pending_cached_bytes','bwp_rb')
                    if len(values)!=len(pairs) or not all(re.fullmatch(r'\d+',values.get(k,'')) for k in keys):diag['malformed_MAC_ignored']+=1;continue
                    try:rnti=int(values['rnti'],16)
                    except (KeyError,ValueError):diag['malformed_MAC_ignored']+=1;continue
                    mac.append({**block,'line':number,'rnti':rnti,**{k:int(values[k]) for k in keys}})
    return events,statuses,mac,dict(diag)

def classification(bounds,window):
    lo,hi=bounds;a,b=window['definite_window'];p,q=window['possible_window']
    if lo>=a and hi<=b:return 'interior'
    if hi<p or lo>q:return 'outside'
    return 'boundary_ambiguous'

def crc_summary(events,window,role='ue'):
    groups=collections.defaultdict(collections.Counter);mcs=collections.defaultdict(collections.Counter);phase=collections.defaultdict(collections.Counter)
    inclusion=collections.Counter();offset=window['host_clock_offsets'][role];u=window['clock_half_RTT_uncertainty_seconds'][role]
    required=('mcs','tbs_bits','segments','rv','crc','dl_f','dl_s','done_segments')
    for row in events:
        if row['tag']!=2:continue
        if not all(type(row.get(k)) is int for k in required) or row['crc'] not in (0,1):inclusion['invalid_CRC_metadata']+=1;continue
        wall=row['wall_ns']/1e9-offset;where=classification((wall-u,wall+u),window);inclusion[where]+=1
        if where!='interior':continue
        key=tuple(row[k] for k in ('mcs','tbs_bits','segments','rv'));groups[key]['n']+=1;groups[key]['crc_fail']+=row['crc']==0
        if row['rv']==0:
            mcs[row['mcs']]['n']+=1;mcs[row['mcs']]['crc_fail']+=row['crc']==0
            label='odd_slot0' if row['dl_s']==0 and row['dl_f']%2 else 'even_slot0' if row['dl_s']==0 else 'slot10' if row['dl_s']==10 else 'other'
            phase[(row['mcs'],row['tbs_bits'],label)]['n']+=1;phase[(row['mcs'],row['tbs_bits'],label)]['crc_fail']+=row['crc']==0
    return {'window_inclusion':dict(inclusion),'rv0_by_mcs':[dict(mcs=k,**v) for k,v in sorted(mcs.items())],
            'mcs_tbs_segments_rv':[dict(zip(('mcs','tbs_bits','segments','rv'),k),**v) for k,v in sorted(groups.items())],
            'rv2_total':{'n':sum(v['n'] for k,v in groups.items() if k[3]==2),'crc_fail':sum(v['crc_fail'] for k,v in groups.items() if k[3]==2)},
            'rv0_exact_TBS_phase':[dict(mcs=k[0],tbs_bits=k[1],phase=k[2],**v) for k,v in sorted(phase.items())],
            'scope':'All complete UE_CRC records inside the definite TCP window; sparse deterministic SFN sampling, not whole-window BLER. RV2 counts are not matched first-transmission rescues.'}

def mac_summary(blocks,events,window):
    anchors=[x for x in events if x['tag']==7 and 0<=x['f']<1024 and 0<=x['s']<20]
    positions=[x['line'] for x in anchors];offset=window['host_clock_offsets']['gnb'];unc=window['clock_half_RTT_uncertainty_seconds']['gnb']
    accepted=[];reasons=collections.Counter();estimated=[]
    for block in blocks:
        i=bisect.bisect_left(positions,block['line'])
        if not 0<i<len(anchors):reasons['missing_two_sided_real_HARQ_anchors']+=1;continue
        left,right=anchors[i-1],anchors[i];pred=[]
        for anchor in (left,right):
            delta=((block['frame']*20+block['slot']-anchor['f']*20-anchor['s']+10240)%20480)-10240
            pred.append(anchor['wall_ns']/1e9-offset+delta*.0005)
        # A wrong10.24s SFN cycle or a long host delay must not be assigned a
        # timestamp. Store inferred bounds only; no invented per-line wall_ns.
        if abs(pred[0]-pred[1])>.25:reasons['inconsistent_frame_cycle_or_processing_delay']+=1;continue
        bounds=[min(pred)-unc,max(pred)+unc]
        current={**block,'nominal_radio_frame_local_bounds':bounds,
                 'anchor_lines':[left['line'],right['line']],'anchor_frame_prediction_spread_ms':abs(pred[0]-pred[1])*1000}
        estimated.append(current)
    for before,after in zip(estimated,estimated[1:]):
        frames=(after['frame']-before['frame'])%1024
        if frames!=128 or before['slot']!=0 or after['slot']!=0 or before['rnti']!=after['rnti']:
            reasons['nonadjacent_128frame_or_RNTI_interval']+=1;continue
        if classification((before['nominal_radio_frame_local_bounds'][0],after['nominal_radio_frame_local_bounds'][1]),window)!='interior':
            reasons['counter_interval_not_fully_inside_definite_window']+=1;continue
        keys=('new_pdsch','retx_pdsch','new_rb','retx_rb','tbs_bytes','rlc_pdu_bytes','rlc_pdus')
        delta={k:after[k]-before[k] for k in keys}
        if any(v<0 for v in delta.values()):reasons['counter_reset']+=1;continue
        accepted.append({'from_line':before['line'],'to_line':after['line'],'frame_before':before['frame'],'frame_after':after['frame'],
                         'radio_seconds':1.28,'delta':delta,'pending_cached_bytes':after['pending_cached_bytes'],'bwp_rb':after['bwp_rb']})
    seconds=sum(x['radio_seconds'] for x in accepted);sums={k:sum(x['delta'][k] for x in accepted) for k in ('new_pdsch','retx_pdsch','new_rb','retx_rb','tbs_bytes','rlc_pdu_bytes','rlc_pdus')}
    return {'status':'nominal_radio_frame_aligned_subset' if accepted else 'unavailable_without_unambiguous_MAC_frame_anchors',
            'interval_count':len(accepted),'nominal_radio_seconds':seconds,'totals':sums,
            'new_PDSCH_per_radio_second':sums['new_pdsch']/seconds if seconds else None,
            'new_PRB_per_PDSCH':sums['new_rb']/sums['new_pdsch'] if sums['new_pdsch'] else None,
            'scheduled_TBS_Mbps':8*sums['tbs_bytes']/seconds/1e6 if seconds else None,
            'RLC_PDU_Mbps':8*sums['rlc_pdu_bytes']/seconds/1e6 if seconds else None,
            'pending_cached_bytes':stats([x['pending_cached_bytes'] for x in accepted]),
            'pending_zero_samples':sum(x['pending_cached_bytes']==0 for x in accepted),
            'BWP_RBs':sorted({x['bwp_rb'] for x in accepted}),'exclusions':dict(reasons),
            'anchor_prediction_spread_ms':stats([x['anchor_frame_prediction_spread_ms'] for x in estimated]),
            'selected_counter_intervals':accepted,
            'scope':'MAC lines have no timestamps. Only explicit Frame.Slot labels aligned consistently from surrounding real GNB_MAC timestamp records are used. Rates divide by nominal128-frame intervals, not fabricated wall-event timestamps; precise scheduler print time and short stalls remain unknown.'}

def analyze(case,gnb_case,ue_case,measurement=None):
    for name in (case,gnb_case,ue_case):need(re.fullmatch('[A-Za-z0-9_-]+',name),'Invalid case')
    measurement=measurement or case+'-tcp';need(re.fullmatch('[A-Za-z0-9_-]+',measurement),'Invalid measurement')
    directory=ROOT/'evidence'/measurement;result=load(directory/'result.json');client=load(directory/'client.json')
    outcome=load(ROOT/'evidence'/(case+'-control')/'outcome.json')
    need(outcome['case']==case and result['name']==measurement,'Control/result mismatch')
    window=time_window(result,client,outcome);identities={};paths={}
    for role,session in (('gnb',gnb_case),('ue',ue_case)):
        before=result['transport_before']['radio_threads'][role];after=result['transport_after']['radio_threads'][role]
        need(before['role']==after['role']==role and before['case']==after['case']==session,'Explicit case does not match actual measured process')
        keys=('pid','process_start_ticks','exe','exe_sha256','boot_id')
        need(all(before[k]==after[k] for k in keys),'Process identity changed during TCP window')
        identities[role]={k:before[k] for k in keys};paths[role]=ROOT/'private_snapshots/recent'/session/role/'radio.log'
        manifest=load(paths[role].with_name('manifest.json'))
        need(manifest['role']==role and manifest['files'][before['exe']]==before['exe_sha256'],'Collected log manifest differs from measured main')
    ue,us,_,ud=parse(paths['ue'],'ue');gnb,gs,mac,gd=parse(paths['gnb'],'gnb')
    transport=transport_delta(result)
    for role in ('gnb','ue'):
        for port,row in transport['radio'].get(role,{}).items():
            if not isinstance(row,dict) or row.get('error'):continue
            old=result['transport_before'][role]['ports'][port];new=result['transport_after'][role]['ports'][port]
            for k in ('ibytes','obytes'):row[k]=new['stats']['/ethdev/stats'][k]-old['stats']['/ethdev/stats'][k]
            xold=old.get('xstats',{}).get('/ethdev/xstats',{});xnew=new.get('xstats',{}).get('/ethdev/xstats',{})
            row['xstats_delta']={k:xnew[k]-xold[k] for k in xold if k in xnew and any(word in k for word in ('out_of_buffer','discard','errors','nombuf'))}
    statuses={}
    for role,rows in (('gnb',gs),('ue',us)):
        for status in rows:
            key=role+':'+status.get('site','unknown');statuses[key]=status
    return {'case':case,'measurement':measurement,'actual_radio_cases':{'gnb':gnb_case,'ue':ue_case},'identity':identities,
            'TCP':{k:result.get(k) for k in ('receiver_mbps','requested_seconds','streams','congestion','direction','full_window')},
            'tcp_window':window,'UE_CRC':crc_summary(ue,window),'MAC':mac_summary(mac,gnb,window),
            'transport_deltas':transport,'collector_final_status':statuses,'parse_diagnostics':{'gnb':gd,'ue':ud},
            'provenance':{'logs':{r:{'path':str(p),'sha256':sha(p)} for r,p in paths.items()},'result_sha256':sha(directory/'result.json'),
                          'control_sha256':sha(ROOT/'evidence'/(case+'-control')/'outcome.json'),'analyzer_sha256':sha(Path(__file__))},
            'limitations':['CRC counts exclude ambiguous one-second client timestamp boundaries; nominal full-window throughput remains unchanged.',
                           'Static clock calibration does not establish drift-free cross-host or raw-monotonic event timing over an hour.',
                           'MAC interval assignment is explicitly inferred from radio frames, not direct timestamped MAC logging; inconsistent/no-anchor intervals are omitted.',
                           'No full HARQ correlation, causal feedback attribution, silent reuse of original pre-recovery gNB logs, or source-case modification is performed.',
                           'NIC deltas cover the actual before/after telemetry snapshot interval, slightly wider than the client TCP interval. Undrained UE bank1 loss is reported separately.']}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case');p.add_argument('--gnb-case',required=True);p.add_argument('--ue-case',required=True);p.add_argument('--measurement')
    a=p.parse_args();report=analyze(a.case,a.gnb_case,a.ue_case,a.measurement);OUT.mkdir(exist_ok=True)
    destination=OUT/(report['measurement']+'-summary.json');need(not destination.is_symlink(),'Unsafe summary path')
    destination.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'output':str(destination),'TCP':report['TCP'],'CRC_window':report['UE_CRC']['window_inclusion'],
                      'RV0':report['UE_CRC']['rv0_by_mcs'],'MAC':{k:report['MAC'][k] for k in ('status','interval_count','nominal_radio_seconds','new_PDSCH_per_radio_second','new_PRB_per_PDSCH','scheduled_TBS_Mbps','pending_cached_bytes')}},indent=2))
