"""Compact independent synthesis of existing cases; no RF or host access."""
from pathlib import Path
import collections,hashlib,json,re,statistics
R=Path(__file__).resolve().parents[1]
cases={}
for case in ('fooff208','foon209','fooff210','ulphase219','left220','leftfo221','leftfo222','chest223','cap18224'):
 d=R/'private_snapshots/recent'/case
 u=json.loads((d/'ue/manifest.json').read_text());g=json.loads((d/'gnb/manifest.json').read_text())
 result=json.loads((R/'evidence'/f'{case}-tcp/result.json').read_text())
 server=json.loads((R/'evidence'/f'{case}-tcp/server.json').read_text())
 rows=[s for i in server['intervals']for s in i['streams']if s.get('sender')]
 ul=(d/'ue/radio.log').read_text(encoding='utf8',errors='replace');gl=(d/'gnb/radio.log').read_text(encoding='utf8',errors='replace')
 item={'receiver_mbps':result['receiver_mbps'],'full_window':result['full_window'],'requested_seconds':result['requested_seconds'],
       'CC':server['end'].get('sender_tcp_congestion'),'DL_cap':g['experiment_options']['dl_max_mcs'],
       'UL_lower_only':g['experiment_options'].get('ul_lower_band_only',False),'gnb_chest_freq':g['experiment_options'].get('gnb_chest_freq',0),
       'FO_env':u['env'].get('OAI_FO_PHASE_CONTINUOUS'),'FO_INIT_count':ul.count('FO_PHASE_CONTINUOUS_INIT'),
       'initial_CFO_Hz':[int(x)for x in re.findall(r'carrier off (-?\d+) Hz',ul)],
       'retx':sum(x['retransmits']for x in rows),'intervals_with_retx':sum(x['retransmits']>0 for x in rows),'intervals':len(rows),
       'cwnd_median_bytes':statistics.median(x['snd_cwnd']for x in rows),'RTT_median_us':statistics.median(x['rtt']for x in rows),
       'late_PDCP_unique_COUNT':len(set(re.findall(r'discard NR PDU rcvd_count=(\d+), entity->rx_deliv',ul))),
       'UE_main_sha256':next(v for k,v in u['files'].items()if k.endswith('/nr-uesoftmodem'))}
 f=d/'gnb/ul-outcome-final.json'
 if f.exists():
  x=json.loads(f.read_text());item['UL_after5000']=x['totals']['after5000']
  item['UL_odd19_round0']=next(b for b in x['buckets']if b['window']=='after5000'and b['parity']==1 and b['slot']==19 and b['round']==0)
 pat=r'ulsch_rounds (\d+)/(\d+)/(\d+)/(\d+).*?BLER ([.\d]+) MCS \((\d+)\) (\d+).*?NPRB (\d+) SNR ([-.\d]+).*?goodput ([.\d]+) Mbps'
 logs=[m.groups()for m in re.finditer(pat,gl)if int(m[1])>5000]
 if logs:item['UL_periodic_after_round0_5000']={'MCS_histogram':dict(collections.Counter(x[6]for x in logs)),
          'goodput_mean_mbps':statistics.mean(float(x[9])for x in logs),'BLER_median':statistics.median(float(x[4])for x in logs),
          'scope':'Periodic sampled statistics, not exact TCP-window integrated throughput'}
 cases[case]=item
supplier=[]
for name,side in [('tcp_dl_1','client'),('tcp_dl_2','client'),('tcp_ul_1','server'),('tcp_ul_2','server')]:
 p=R/'evidence/supplier-20261103'/f'{name}_{side}.json';x=json.loads(p.read_text());e=x['end'];t=x['start']['test_start'];v=e['sum_received']
 supplier.append({'test':name,'source_side':side,'protocol':t['protocol'],'streams':t['num_streams'],'reverse':t['reverse'],'omit':t['omit'],'requested_s':t['duration'],
 'receiver_s':v['seconds'],'receiver_bytes':v['bytes'],'receiver_mbps':v['bits_per_second']/1e6,'sender_flag_in_receiver_record':v['sender'],
 'sender_CC':e.get('sender_tcp_congestion'),'receiver_CC':e.get('receiver_tcp_congestion'),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
report={'scope':'Independent local synthesis, plus primary web sources; no root edit, owned-host SSH or RF',
 'cases':cases,'supplier_actual_iperf':supplier,
 'evidence_conclusions':[
  '208/209/210 were same-main FO OFF/ON/OFF with original right-band allocation:61.55–62.02Mbps. They do not show a throughput benefit in that bottlenecked configuration.',
  '220->221 changes FO OFF->ON after lower-band exclusion at DLcap17 and improves62.11->89.51Mbps, with UL average periodic1.70->2.14Mbps. This is one temporal pair; repeat and joint-control limitations remain.',
  '221 and222 are both FO ON.222 changes DLcap17->19, raising actual DL failures/feedback losses; calling222 an FO regression would be wrong.',
  '223 chest1 gives87.82 vs22189.51Mbps; UL average2.12vs2.14Mbps. Its asymmetric parity/slot error redistribution is not proof of uniform estimator improvement.',
  '224 cap18 achieves only36.72Mbps while sampled full-size MCS18 transport blocks decode well.234unique latePDCP COUNT and234TCP retransmissions are dispersed across43/60intervals, maintaining a smallCUBIC window. Same-count correspondence is evidence of an interaction, not packet-level proof.',
  'Old intra-call FO increment quantization is1875Hz at122.88Msps/chunk128, with zero increment for strictabsFO<937.5Hz. The current candidate fixes an actual numerical defect but not RF gain, all residual CFO tracking, or all cross-call state.' ],
 'ranked_next_options':[
  {'priority':1,'option':'Finish registered gNB16-iteration versus8 comparison with cap17/FOON/lowerband unchanged','reason':'Tests decoder-budget limitation without modifying bits or CRC. If failures persist unchanged, do not keep raising iterations blindly.','status':'Separate reviewed config preview, root controls execution'},
  {'priority':2,'option':'cap18 same-radio-profile BBR comparison, and separately CUBIC PDCP100->200 with actual receivedRRC gate','reason':'224 has frequent small latePDCP loss and smallcwnd despite low DLaggregateBLER. This tests transport/reordering amplification; does not repair PHY.200 can add100ms gap wait and cannot recover packets delayed beyond it.','age_evidence':'No timer-start/expiry capture, so the proportion of100–200ms recoverable gaps is unknown.'},
  {'priority':3,'option':'Existing UL BLERlower.05->.11, upper.15 unchanged, min0/max28 unchanged','reason':'A legitimate adaptive-MCS diagnostic when errors stay in deadband. Can exploreMCS2/3 and ACK capacity, but does not fix anyMCS1CRCfailure and may increaseHARQlatency.','status':'Previously prepared config-only candidate, not applied by this agent; lower priority than direct receiver test'},
  {'priority':4,'option':'If needed, sparse actual UL DMRS/LLR metadata for comparable left/right grants at fixed MCS/size','reason':'Distinguish hardware frequency response from estimator/LLR scale. Existing CQI is a receiver-derived estimate; fixedPUSCHAMP lacks calibratedTPC actuation. Do not raiseTXpower or assertPA impairment without evidence.','cost':'Would require new bounded observation approval; no implementation here'}],
 'not_recommended_without_more_evidence':[
  'Do not increase ULminimumMCS as a claimed CRC fix, suppress feedback failures, remove genuineCRC, or hide packet loss with partial windows.',
  'Native chest-time1 is another receiver mode but averages complex estimates with saturating16-bit sums before division and no inter-DMRS phase alignment. It may help slow/static channels or harm residualCFO/highheadroom cases; not an unqualified next fix.',
  'UCI-on-PUSCH packing differs in old/newUE source, but current gNB setsuci_OnPUSCH=NULL and current dedicatedPUCCH/PUSCH time resources avoid that normal overlap. No current proof this dormant path explains219.'],
 'paper_profile':{
  'acceptable':'Explicit native Linux6.8 BBRv1 single-stream TCP receivergoodput is a valid declared experimental application profile. Report exactduration, direction,CC/kernel,streams,bytes,retransmissions,latency,radio configuration, security and all exclusions. It is not a claim that genericTCP/CUBIC or everyroboticworkload reaches the same rate.',
  'fair_comparison':'For supplier comparison include both systems under the same CUBIC settings and same windows; BBR is a separate transport-treatment factor. Current legalchannel versus historical bandedge-defective100MHz results are not identical RF conditions.',
  'supplier_proves':'Two archived30s single-stream CUBIC TCP downlink receiver results194.089 and200.976Mbps, plus twoULreceiver results20.220 and20.117Mbps. Realreceiverbytes and direction recorded; these are not fourstream/UDP/offered-rate substitutes.',
  'supplier_does_not_prove':'No new simultaneous samehardware/host/cell/security/configurationA-B. Exact historicalRRC/security/control-register snapshots are incomplete; present defaultsource/config does not fill that gap. No evidence here of fabricateduserplane or hiddencheating, and no proof allpossible optimizations were absent.',
  'standards_boundary':'CUBIC RFC9438 is StandardsTrack. The current IETFBBR draft describesBBRv3 and is work inprogress, not a certification of this kernelBBRv1. A research transport choice and a calibrated3GPP RF/conformance result are separate claims.'},
 'primary_sources':[
  {'url':'https://software.es.net/iperf/invoking.html','supports':'iperf3 receiverthroughput,reverse,streams and selectableTCPcongestion options; discloseexplicitoptimizations'},
  {'url':'https://www.rfc-editor.org/rfc/rfc9438.html','supports':'CUBIC is a standardTCPcongestioncontrolalgorithm and StandardsTrack specification'},
  {'url':'https://datatracker.ietf.org/doc/html/draft-ietf-ccwg-bbr-07','supports':'November2026 activeExperimentalInternetDraft specifiesBBRv3; not equivalent to kernel6.8BBRv1'}],
 'supporting_artifacts':['audit_validity_20261114/cap18224-pdcp-gap-evidence.json','audit_validity_20261114/ul-pusch-receiver-source-audit-20261116.json','audit_resync_20261114/timing/ul_outcome/221-222-harq-fo-comparison.json','audit_resync_20261114/phy/fo_continuous/real-iq-comparison.json']}
p=R/'audit_validity_20261114/ul-fo-next-options-and-paper-profile-20261116.json';p.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8');print(json.dumps({'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'cases':len(cases)}))
