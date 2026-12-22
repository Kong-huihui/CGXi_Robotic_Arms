from pathlib import Path
import hashlib
import json

HERE=Path(__file__).resolve().parent
cases={c:json.loads((HERE/(c+'-compact-metrics.json')).read_text()) for c in ['long148','software158','software159','fonocap160']}
report={'status':'local_collected_evidence_only_no_remote_action',
 'sustained_decode_observation':{
  'software158_300s':{'mcs19_rv0_fail_n':[23,10674],'first5000_fail':15,'remaining5662_fail':8,
                      'minute_fail_n':[[9,2127],[4,2060],[2,2383],[4,2086],[4,2006]]},
  'software159_600s':{'mcs19_rv0_fail_n':[41,20214],'first5000_fail':7,'remaining15201_fail':34,
                      'minute_fail_n':[[2,2093],[3,2165],[4,2255],[7,2085],[3,2000],[10,1975],[2,2116],[2,2005],[2,1822],[6,1685]]},
  'long148_300s':{'mcs19_rv0_fail_n':[526,8517],'first5000_fail':271,'remaining3507_fail':252},
  'conclusion':'Low sampled MCS19 decoding errors persist through both software-FO long trials, including the final159 throughput trough. The late throughput loss is not a sustained increase in sampled DL CRC failures.',
  'causal_limit':'148→158 changes initialRX2/post1 to fixedRX1 and hardwareFO to softwareFO1. Lower df596→997d and LDPC bb4→1d44 also changed while new candidates stayed OFF. Host RX missed counts and temporal radio conditions differ. Earlier hardwareFO1532/2292 and fixedRX1 hardware1553/1498 already had similarly low MCS19 errors; no isolated FO efficacy claim.'},
 'matched_full_TB_odd_slot0':{c:[r for r in d['mcs_tbs_phase_rv0']if r['mcs']==19 and r['tbs_bits']==118896]for c,d in cases.items()if c!='fonocap160'},
 'feedback_and_delivery':{c:{'harq':d['harq_chain_counts'],'tcp_retransmits':d['tcp_retransmits'],
                              'pdcp_late':d['pdcp_late_records'],'steady_mac':d['steady_mac'],
                              'gnb_imissed':d['transport_deltas']['radio']['gnb']['0']['imissed']}for c,d in cases.items()},
 'software159_trough':{
  'long_tail':'Approx584.95–596.47s:9 complete radio intervals at0.25485–0.26432Mbps RLC,40.6–43newPDSCH/s,pending_cached0 throughout,mostlyMCS19. TCP remains4MSS5792, RTT0.572→12.44s,zero TCP retransmits. Entrance interval has126DTX/32HARQabort; subsequent intervals mostly0DTX.',
  'different_RTO_event':'498–502s:26 sampled CRC all pass,13 successfully generated ACKs fail at gNB,MAC502DTX/130HARQaborts, TCP1MSS1448 with repeated retransmission and fixed RTT55.7ms. Do not conflate with slow4MSS recovery.',
  'codebook_event':'At493.119s a single UE1-bit/gNB2-bit codebook mismatch (samePRB8/symbol13/CS0). UE CRC already failed and gNBno_conf1. Lost DCI is possible; one sample does not establish a software codebook defect.',
  'mechanism_limit':'Observed0.26Mbps strongly matches the separately tested45ms oldest-SDU RLC poll recovery mechanism. No actual in-flight RLC wait-list/STATUS SN trace exists for this run, so the causal identification remains an inference.'},
 'fonocap160_threshold':{
  'mcs_rv0_fail_n':{k:v for k,v in cases['fonocap160']['first_transmission_mcs'].items()if int(k)>=19},
  'exact_groups':[r for r in cases['fonocap160']['mcs_tbs_segments_rv']if r['mcs']>=20 and r['n']>=5],
  'phase':[r for r in cases['fonocap160']['mcs_tbs_phase_rv0']if r['mcs']>=20 and r['n']>=3],
  'findings':['MCS21 RV0 fails93/94; fullTB143400/C18 fails75/75, shortTB53288/C7 fails8/8, while RV2 fullTB81/81 and shortTB11/11 pass. This is not confined to C18 or one slot phase.',
              'MCS20 fullTB131176/C16 fails4/98:odd-slot03/8,slot101/11,other0/79. MCS19 fullTB118896 passes153/153 in this trial.',
              'Uncapped controller spends most time atMCS17; MACmedianBLER0.09474 and HARQ-RB5.49% reduce receiver goodput to85.84Mbps. SoftwareFO does not rescue MCS21 under this observed setup.',
              'Keep currentcap19 for reproducible profile. TX28 versus26 with fixedRX1/softwareFO and noMCSlimit is a clean reversible way to test whether reducedTX clipping improves higher-rate coding. A later cap20-only trial is plausible because most MCS20 fullTB succeeds, but this sample is too small and phase-dependent to promise improvement.']},
 'limitations':['Sampling SFN%31=0 is deterministic and phase-selective; sampled ratios are not population BLER or independent binomial trials.',
                'Corrected wall times align repeated SFN cycles; minute boundaries and nearby-line PDCP assignments remain approximate.',
                'Odd-slot0 remains a relative residual hotspot in both software trials, despite a much lower absolute failure count.',
                'MAC active steady rates omit inactive periods; only full receiver TCP windows determine acceptance.'],
 'artifacts':['long148-vs-software158-compact-comparison.json','software158-vs-software159-compact-comparison.json',
              'software159-trough-compact.json','fonocap160-compact-metrics.json'],
 'source_report_hashes':{c:hashlib.sha256((HERE/(c+'-compact-metrics.json')).read_bytes()).hexdigest()for c in cases}}
(HERE/'software158-159-and-fonocap160-findings.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
print('Saved compact long-run and MCS threshold findings.')
