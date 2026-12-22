"""Local-only hardware sample-domain / sparse HARQ / schedstat comparison."""
from pathlib import Path
import bisect,collections,hashlib,json,math,re,statistics,sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'audit_harq_link'))
from correlate import read_trace

def load(path):return json.loads((ROOT/path).read_text(encoding='utf-8'))
def clusters(values,gap=.2):
    groups=[]
    for t in sorted(values):
        if not groups or t-groups[-1][-1]>gap:groups.append([t])
        else:groups[-1].append(t)
    return [{'start':g[0],'end':g[-1],'printed_events':len(g)} for g in groups]
def threads(case):
    d=load(f'evidence/{case}-tcp/result.json');out={}
    for role in ('gnb','ue'):
        a=d['transport_before']['radio_threads'][role];b=d['transport_after']['radio_threads'][role]
        assert all(a[k]==b[k] for k in ('pid','process_start_ticks','exe_sha256','boot_id'))
        before={x['tid']:x for x in a['threads']};rows=[]
        for y in b['threads']:
            x=before.get(y['tid'])
            if not x:continue
            assert x['start_ticks']==y['start_ticks']
            dt=(y['sample_mono_ns']-x['sample_mono_ns'])/1e9
            runtime=(y['schedstat_runtime_ns']-x['schedstat_runtime_ns'])/1e9
            wait=(y['schedstat_run_delay_ns']-x['schedstat_run_delay_ns'])/1e9
            if runtime>.1 or wait>.1:
                rows.append({'comm':y['comm'],'affinity':y['affinity'],'policy':y['scheduler'],'priority':y['priority'],
                             'interval_s':dt,'runtime_s':runtime,'run_delay_s':wait,'runtime_percent':runtime/dt*100,'run_delay_percent':wait/dt*100})
        out[role]=rows
    return out

case='amp197';folder=ROOT/'private_snapshots/recent'/case
text=(folder/'gnb/radio.log').read_text(encoding='utf-8',errors='replace')
base=int(re.search(r'first slot 0:.*timestamp (\d+)',text)[1]);qbase=base//256
summary=load('audit_harq_link/amp197-summary.json')
g,_=read_trace(folder/'gnb/radio.log','gnb',summary['clock_offsets_host_ahead_seconds']['gnb'])
u,_=read_trace(folder/'ue/radio.log','ue',summary['clock_offsets_host_ahead_seconds']['ue'])
hearts=[];sn=[];offsets=[];past=[]
for lineno,line in enumerate(text.splitlines(),1):
    h=re.search(r'log rx total=.*seqN=0x([0-9a-f]+)',line)
    if h:
        low=int(h[1],16);full=qbase+((low-qbase+2**31)%2**32-2**31)
        hearts.append({'line':lineno,'radio_s':(full*256-base)/122880000})
    for m in re.finditer(r'last=(\d+), cur=(\d+);',line):
        a,b=map(int,m.groups())
        # Reject torn/interleaved printed integers outside this experiment epoch.
        if qbase<=b<qbase+122880000*200//256:sn.append((b*256-base)/122880000)
    for m in re.finditer(r'error: timestamp \((\d+)\)',line):offsets.append((int(m[1])-base)/122880000)
    if 'PRACH job is in the past' in line:past.append(lineno)
assert hearts
heart_lines=[h['line'] for h in hearts]
gnb_phy=[]
for r in g:
    if r['tag']!=6:continue
    idx=bisect.bisect_left(heart_lines,r['line'])
    choices=hearts[max(0,idx-1):min(len(hearts),idx+1)]
    near=min(choices,key=lambda h:abs(h['line']-r['line']))
    phase=r['f']*.01+r['s']*.0005
    radio=phase+10.24*round((near['radio_s']-phase)/10.24)
    r=dict(r);r['radio_s']=radio;gnb_phy.append(r)
# Anchor only the first PHY record with the bracketing hardware heartbeats.
# Thereafter unwrap the event's own SFN in monotonic event order. Heavy stdout
# interleaving makes line-distance an unsuitable cycle selector for later rows.
gnb_phy.sort(key=lambda x:x['mono_ns'])
first=gnb_phy[0];idx=bisect.bisect_left(heart_lines,first['line'])
assert 0<idx<len(hearts)
lo,hi=hearts[idx-1]['radio_s'],hearts[idx]['radio_s']
phase=first['f']*.01+first['s']*.0005
candidates=[phase+10.24*n for n in range(30) if lo-.5<=phase+10.24*n<=hi+.5]
assert len(candidates)==1,(lo,hi,candidates)
first['radio_s']=candidates[0]
for previous,current in zip(gnb_phy,gnb_phy[1:]):
    assert 0<=(current['mono_ns']-previous['mono_ns'])/1e9<5.12
    phase=current['f']*.01+current['s']*.0005
    current['radio_s']=phase+10.24*round((previous['radio_s']-phase)/10.24)
intercepts=[r['corrected_wall_s']-r['radio_s'] for r in gnb_phy]
intercept=statistics.median(intercepts)
residual=[(x-intercept)*1e3 for x in intercepts]
assert max(residual)-min(residual)<1000,'SFN cycle mapping inconsistent'
bykey=collections.defaultdict(list)
for r in gnb_phy:bykey[(r['f'],r['s'])].append(r)
windows=clusters(sn+offsets)
rows=[];unmatched=0
for r in u:
    if r['tag']!=2 or r['rv']!=0:continue
    choices=bykey.get((r['f'],r['s']),[])
    if not choices:unmatched+=1;continue
    peer=min(choices,key=lambda x:abs(x['corrected_wall_s']-r['corrected_wall_s']))
    if abs(peer['corrected_wall_s']-r['corrected_wall_s'])>.5:unmatched+=1;continue
    delay=((r['f']*20+r['s'])-(r['dl_f']*20+r['dl_s']))%20480
    assert delay<100
    radio=peer['radio_s']-delay*.0005
    distance=min((max(w['start']-radio,radio-w['end'],0) for w in windows),default=1e9)
    rows.append({'mcs':r['mcs'],'crc_fail':r['crc']==0,'segments':r['segments'],'done':r['done_segments'],'tbs':r['tbs_bits'],
                 'dl_f':r['dl_f'],'dl_s':r['dl_s'],'radio_s':radio,'error_distance_s':distance,
                 'corrected_wall_s':r['corrected_wall_s']})
groups=collections.defaultdict(collections.Counter)
for r in rows:
    for band,label in ((.02,'within20ms'),(.1,'within100ms'),(.5,'within500ms')):
        k=(r['mcs'],label,r['error_distance_s']<=band);groups[k]['n']+=1;groups[k]['crc_fail']+=r['crc_fail']
tcp=load('evidence/amp197-tcp/result.json')
bins=collections.defaultdict(collections.Counter)
for r in rows:
    sec=r['corrected_wall_s']-tcp['started_unix'];b=int(sec//5)*5
    c=bins[(b,r['mcs'])];c['n']+=1;c['crc_fail']+=r['crc_fail'];c['near20ms']+=r['error_distance_s']<=.02
start=tcp['started_unix']-intercept
coverage={}
for pad in (.02,.1,.5):
    merged=[]
    for w in windows:
        a=max(start,w['start']-pad);b=min(start+60,w['end']+pad)
        if a>=b:continue
        if merged and a<=merged[-1][1]:merged[-1][1]=max(merged[-1][1],b)
        else:merged.append([a,b])
    coverage[str(pad)]={'seconds':sum(b-a for a,b in merged),'windows':merged}
report={'case':case,'scope':'local only, no RF/SSH','gnb_origin_raw_sample':base,
 'clock_mapping':{'radio_origin_corrected_wall_median':intercept,'phy_wall_minus_radio_residual_ms_min':min(residual),'max':max(residual),'median':statistics.median(residual),
                  'heartbeat_count':len(hearts),'heartbeat_spacing_seconds':4.096,'trace_collector_interval_s':.25,
                  'tcp_radio_window':[start,start+60],'method':'Anchor first GNB feedback SFN in its two bracketing hardware-sequence heartbeats, then unwrap event SFN in monotonic order with <5.12s gaps; match UE CRC by feedback SFN/slot plus calibrated wall to choose cycle; derive DL slot with exact modular difference. Hardware sample positions are not RF emission timestamps.'},
 'errors':{'printed_sn_total':text.count('rx SN error'),'parsed_in_epoch_sn':len(sn),'negative_timestamp':len(offsets),'negative_tx_offset_total':text.count('error: txaddr_offset'),'prach_past':len(past),
           'clusters':windows,'expanded_TCP_coverage':coverage},
 'matched_crc_rv0':len(rows),'unmatched_crc_rv0':unmatched,
 'crc_vs_error_windows':[dict(mcs=k[0],window=k[1],near=k[2],**v) for k,v in sorted(groups.items())],
 'five_second_crc':[dict(start_s=k[0],mcs=k[1],**v) for k,v in sorted(bins.items())],
 'threads':{c:threads(c) for c in ('amp197','long170')},
 'limits':['Printed errors are censored legacy cntErr events, not complete packet counts. Absence of printed errors is not proof of zero loss.','Thread deltas bound total runnable delay, not IRQ/SMI or cache/memory stalls accounted inside runtime.','HARQ is sparse SFN31 sampling; measured percentages are not full BLER.','SFN-cycle lift uses heartbeat line order only to resolve 10.24s ambiguity; no sub-ms causal timing is inferred from stdout order.','Exact association within20ms is sample-domain proximity, not proof of which transmitted IQ was corrupted.']}
path=Path(__file__).with_name('amp197-host-timing-analysis.json');path.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps({'report':str(path),'mapping':report['clock_mapping'],'error_counts':{k:v for k,v in report['errors'].items() if k not in ('clusters','expanded_TCP_coverage')},'mcs18_19_windows':[r for r in report['crc_vs_error_windows'] if r['mcs']>=18],'coverage':coverage},indent=2))
