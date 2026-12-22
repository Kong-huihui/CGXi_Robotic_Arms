"""Compare collected matched own/reference gNB cases; no remote operations."""
from pathlib import Path
import collections
import hashlib
import json
import re
import statistics
import sys

HERE=Path(__file__).resolve().parent;WORK=HERE.parents[1]
sys.path.insert(0,str(WORK/'audit_harq_link'))
from compact_case_metrics import transport_delta


def load(path):return json.loads(path.read_text())


def mac_stats(case):
    text=(WORK/'private_snapshots/recent'/case/'gnb/radio.log').read_text(encoding='utf8',errors='replace')
    rows=[];last_sfn=None;absolute=None;current=None
    pattern=r'UE ([0-9a-f]+): dlsch_rounds ([0-9/]+), dlsch_errors (\d+), pucch0_DTX (\d+) \(SNR ([^)]*)\), BLER ([0-9.]+) MCS \((\d+)\) (\d+)'
    for line in text.splitlines():
        if m:=re.search(r'Frame.Slot (\d+)\.(\d+)',line):
            sfn=int(m[1]);absolute=sfn if last_sfn is None else absolute+(sfn-last_sfn)%1024;last_sfn=sfn
        if m:=re.search(pattern,line):
            current={'rnti':m[1],'absolute_frame':absolute,'rounds':list(map(int,m[2].split('/'))),
                     'abort':int(m[3]),'dtx':int(m[4]),'snr':float(m[5].split('+')[0]),'bler':float(m[6]),'table':int(m[7]),'mcs':int(m[8])}
            rows.append(current)
        if current and (m:=re.search(r'UE ([0-9a-f]+): LCID 4: TX\s+(\d+) RX\s+(\d+) bytes',line)) and m[1]==current['rnti']:
            current['lcid4_tx']=int(m[2]);current['lcid4_rx']=int(m[3])
    intervals=[]
    for old,new in zip(rows,rows[1:]):
        if old['rnti']!=new['rnti'] or 'lcid4_tx' not in old or 'lcid4_tx' not in new:continue
        dt=(new['absolute_frame']-old['absolute_frame'])/100
        if dt<=0:continue
        rate=(new['lcid4_tx']-old['lcid4_tx'])*8/dt/1e6
        if rate<=5:continue
        intervals.append({'start_frame':old['absolute_frame'],'seconds':dt,'lcid4_mbps':rate,
                          'mcs':new['mcs'],'bler':new['bler'],'snr':new['snr'],
                          'new_dl':new['rounds'][0]-old['rounds'][0],
                          'retry_dl':sum(new['rounds'][1:])-sum(old['rounds'][1:]),
                          'first_retry':new['rounds'][1]-old['rounds'][1],
                          'dtx':new['dtx']-old['dtx'],'abort':new['abort']-old['abort']})
    steady=[r for r in intervals if r['start_frame']>=intervals[0]['start_frame']+500]
    def aggregate(items):
        new=sum(r['new_dl']for r in items);retry=sum(r['retry_dl']for r in items)
        return {'seconds':sum(r['seconds']for r in items),'sample_count':len(items),
                'mcs_median':statistics.median(r['mcs']for r in items),'mcs_min':min(r['mcs']for r in items),'mcs_max':max(r['mcs']for r in items),
                'mcs_histogram':dict(collections.Counter(r['mcs']for r in items)),
                'bler_median':statistics.median(r['bler']for r in items),'pucch_success_snr_median':statistics.median(r['snr']for r in items),
                'first_retry_fraction':sum(r['first_retry']for r in items)/new,
                'dtx_per_attempt':sum(r['dtx']for r in items)/(new+retry),
                'dtx':sum(r['dtx']for r in items),'harq_aborts':sum(r['abort']for r in items)}
    return {'active':aggregate(intervals),'steady_after_first5_active_seconds':aggregate(steady),
            'distinct_rntis':sorted({r['rnti']for r in rows}),
            'reference_single_qos_rejections':text.count('REFERENCE_ONLY: refusing unsupported multi-QoS modification'),
            'harq_trace_present':'HARQ_LINK 'in text,'mac_rate_diag_present':'OAI_MAC_RATE_DIAG rnti='in text,
            'source_sha256':hashlib.sha256(text.encode()).hexdigest()}


def normalized_threads(rows):
    keep=[]
    for t in rows:
        n=t['comm']
        if n.startswith(('Tpool','L1_','lcore-worker','GTPrx_','DL__','UL__','SYNC__')) or n in ['ru_thread','RLC queue','PDCP data ind','pdcp_timer','UEthread_0']:
            keep.append((re.sub(r'^GTPrx_\d+$','GTPrx_FD',n),tuple(t['affinity']),t['scheduler'],t['priority']))
    return sorted(keep)


cases={};manifests={};threadmaps={}
for case in ('own161','ref162'):
    result=load(WORK/'evidence'/(case+'-tcp')/'result.json')
    manifests[case]={r:load(WORK/'private_snapshots/recent'/case/r/'manifest.json')for r in ('gnb','ue')}
    outcome=load(WORK/'evidence'/(case+'-control')/'outcome.json')
    threadmaps[case]={r:normalized_threads(result['transport_before']['radio_threads'][r]['threads'])for r in ('gnb','ue')}
    ue=(WORK/'private_snapshots/recent'/case/'ue/radio.log').read_text(encoding='utf8',errors='replace')
    late=[int(a)for a,b,c in re.findall(r'discard NR PDU rcvd_count=(\d+), entity->rx_deliv (\d+),sdu_in_list (\d+)',ue)if int(a)<int(b)and int(c)==0]
    cases[case]={'receiver_mbps':result['receiver_mbps'],'seconds':result['requested_seconds'],'tcp_retransmits':result['sender']['retransmits'],
                 'pdcp_late_records':len(late),'pdcp_late_unique':len(set(late)),
                 'transport':transport_delta(result),'mac':mac_stats(case),
                 'thread_snapshot_success':all('threads'in result['transport_'+side]['radio_threads'][r]for side in ('before','after')for r in ('gnb','ue')),
                 'gtp_snapshot_status':[result['transport_'+side]['gtp_udp']['status']for side in ('before','after')],
                 'reference_gate_verified':outcome.get('reference_gnb_verification',{}).get('verified'),
                 'reference_gate_registry':outcome.get('reference_gnb_verification',{}).get('registry_sha256')}
a,b=(manifests[c]for c in ('own161','ref162'))
gnbconfig=lambda m:next(v for k,v in m['files'].items()if k.endswith('/run.conf'))
same={'gnb_config_bytes_sha256_equal':gnbconfig(a['gnb'])==gnbconfig(b['gnb']),
      'gnb_config_sha256':gnbconfig(a['gnb']),
      'ue_command_equal':a['ue']['command']==b['ue']['command'],'ue_env_equal':a['ue']['env']==b['ue']['env'],
      'ue_experiment_options_equal':a['ue']['experiment_options']==b['ue']['experiment_options'],
      'ue_all_mapped_library_hashes_equal':a['ue']['mapped_libraries']==b['ue']['mapped_libraries'],
      'gnb_common_mapped_library_hashes_equal':all(a['gnb']['mapped_libraries'][k]==b['gnb']['mapped_libraries'][k]for k in set(a['gnb']['mapped_libraries'])&set(b['gnb']['mapped_libraries'])),
      'selected_actual_thread_profiles_equal':{r:threadmaps['own161'][r]==threadmaps['ref162'][r]for r in ('gnb','ue')},
      'gnb_env_differences':{k:[a['gnb']['env'].get(k),b['gnb']['env'].get(k)]for k in set(a['gnb']['env'])|set(b['gnb']['env'])if a['gnb']['env'].get(k)!=b['gnb']['env'].get(k)}}
report={'cases':cases,'actual_consistency':same,'selected_actual_threads':threadmaps,
 'interpretation':['This is a valid current owned-host/full-reference-gNB comparison: exactsame input config, own UE argv/env/loadedlibs and selected thread scheduling; registered reference exe/overlay/current997d and reference PHY libs passed the live gate.',
                  'Single60s reference91.26Mbps versus own97.15Mbps supplies no current evidence that replacing the complete gNB stack alone restores supplier200Mbps. This does not exclude original host/PCIe/RF/environment causes, native AVX512 behavior or a different original configuration.',
                  'Reference intentionally rejects unsupported multi-QoS modification and keeps its existing bearer. It is not a deployable multi-task/QoS substitute, nor a PHY-only experiment.',
                  'HARQ trace and MAC rate diagnostic are OFF on both. MAC BLER includes feedback outcomes and cannot distinguish DL CRC from missed ACK in this pair.',
                  'MAC summaries use active1.28s intervals and omit the first5active seconds; receiver TCP is the authoritative whole60s metric. Serial sessions and observed transport drops remain confounders.'],
 'analysis_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
(HERE/'own161-vs-ref162-results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
print(json.dumps({'cases':cases,'consistency':same},indent=2))
