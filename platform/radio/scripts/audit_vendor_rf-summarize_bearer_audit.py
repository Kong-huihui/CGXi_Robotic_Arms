"""Produce sanitized local-only bearer audit and repeatable PDCP/TCP counts."""
from pathlib import Path
import argparse,collections,hashlib,json,re
ROOT=Path(__file__).resolve().parents[1];OUT=Path(__file__).resolve().parent
ap=argparse.ArgumentParser();ap.add_argument('--cases',nargs='*',default=['ctrl127','ctrl128','paired129','pairoff130','pairon131','trace132','four133','feedback135','pipeline136','worker137']);args=ap.parse_args()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):return json.loads(p.read_text(encoding='utf-8'))
counts={}
for case in args.cases:
 resultp=ROOT/'evidence'/(case+'-tcp')/'result.json'
 if not resultp.exists():continue
 result=load(resultp);row={'receiver_mbps':result['receiver']['bits_per_second']/1e6,'TCP_sender_retransmits':result['sender']['retransmits'],'result_sha256':sha(resultp),'role':{}}
 for role in ['gnb','ue']:
  p=ROOT/'private_snapshots/recent'/case/role/'radio.log'
  if not p.exists():continue
  text=p.read_text(encoding='utf-8',errors='replace')
  events=[tuple(map(int,v))for v in re.findall(r'discard NR PDU rcvd_count=(\d+), entity->rx_deliv (\d+),sdu_in_list (\d+)',text)]
  late=[(a,b,c)for a,b,c in events if a<b and c==0]
  groups=collections.Counter(b for a,b,c in late)
  rlcack=re.findall(r'ack_sn \((\d+)\) not valid \(tx_next_ack (\d+) tx_next (\d+)\)',text)
  row['role'][role]={'radio_sha256':sha(p),'discard_messages':len(events),'late_no_buffer_duplicate':len(late),'unique_late_COUNT':len(set(a for a,b,c in late)),
       'rx_deliv_groups':len(groups),'group_sizes':list(groups.values()),'max_COUNT_lag':max([b-a for a,b,c in late],default=0),
       'RLC_stale_status_messages':len(rlcack),'bad_sdu_or_queue_full_messages':len(re.findall(r'bad NACK|inconsistent SDU|bad SDU|queue is full',text))}
 if 'ue' in row['role']:row['UE_late_equals_TCP_retransmits']=row['role']['ue']['late_no_buffer_duplicate']==row['TCP_sender_retransmits']
 counts[case]=row
(OUT/'pdcp_late_vs_tcp.json').write_text(json.dumps(counts,indent=2),encoding='utf-8')
gmanifest=load(OUT/'bearer_source_gnb/manifest.json')
uefiles=load(ROOT/'audit_timing/pipeline_build_execution/operation/baseline.json')['source']['files']
shared={p:uefiles.get(p)==d.get('sha256')for p,d in gmanifest['files'].items()if any(s in p for s in ['/nr_pdcp/','/nr_rlc/','/nr_sdap/'])}
assert all(shared.values())
pdcp_h=(OUT/'bearer_config_source_gnb/openair2/LAYER2/nr_pdcp/nr_pdcp_configuration.h').read_text(encoding='utf-8')
vals=re.search(r'#define VALUES_NR_PDCP_T_REORDERING \\\n(.*?)#define VALUES_NR_PDCP_T_REORDERING_STR',pdcp_h,re.S).group(1)
vals=re.sub(r'/\*.*?\*/','',vals,flags=re.S);table=list(map(int,re.findall(r'-?\d+',vals)))
assert table[14]==100 and table[19]==200
report={
 'scope':'Read-only own gNB and supplier source/config collection; no own UE SSH, radio start, original-tree edit or production deployment. Small parser ASan/UBSan test used a new idle supplier /tmp directory.',
 'principal_finding':{'matched_rounds':[k for k,v in counts.items()if v.get('UE_late_equals_TCP_retransmits')],
   'counterexamples':[k for k,v in counts.items()if not v.get('UE_late_equals_TCP_retransmits')],
   'interpretation':'UE late PDCP discards match TCP retransmissions exactly in nine ordinary trials; pipeline136 is a clear counterexample with additional loss. Strong evidence for a recoverable-RLC-data/PDCP-deadline interaction, not proof that it explains all throughput loss.',
   'limitations':'COUNT totals, not TCP sequence matching or per-gap timestamps. Existing INFO logs do not count timer expiry or measure queue residence. Whole radio log counts may include startup/cleanup; business payload dominates these trials.'},
 'current_vs_vendor_defaults':{'mode':'RLC AM (um_on_default_drb defaults0)','t_poll_retransmit_ms':45,'t_reassembly_ms':15,'t_status_prohibit_ms':15,'poll_pdu':64,'poll_byte_bytes':512000,'max_retx_threshold':32,'RLC_SN_bits':18,'PDCP_SN_bits':18,'PDCP_reordering_ms':100,'PDCP_discard_timer':'infinity','SR_period_slots':10,'SR_period_ms_at_mu1':5,'periodic_BSR_ms':5,'retx_BSR_ms':80,'sr_ProhibitTimer_ms':0,'sr_TransMax':64,
    'evidence':'trace132 actual run.conf SHA matches runtime manifest exactly and has no timer/mode overrides; supplier existing 273PRB.dpdk.conf also has none. Header DRB AM/UM/PDCP defaults match. Historical Nov3 temporary run.conf no longer preserved, so exact historical runtime timers are inferred from source/defaults, not decoded RRC evidence.'},
 'config_hashes':{r:load(OUT/('bearer_source_'+r)/'manifest.json')['config_sha256']for r in ['gnb','vendor_gnb','vendor_ue']},
 'own_UE_evidence':'Eight PDCP/RLC/SDAP source hashes in timing-agent RF-off pipeline baseline equal current own gNB files exactly; no new own UE read was necessary.',
 'own_UE_same_source_hashes':shared,
 'implementation_differences':[
  'nr_rlc_entity_am.c: own adds only inconsistent segment-gap rejection in reassemble_and_deliver, at line189. No corresponding bad-SDU logs in measured rounds.',
  'nr_pdcp_entity.c: own fixes SDAP End-Marker minimum length and empty cipher spans. receive count ordering, reordering timer and ordinary payload cipher semantics remain same.',
  'nr_pdcp_timer_thread.c and nr_pdcp_entity.h are byte-identical vendor/current. Both UE entrypoints use REALTIME ms tick rather than slot-rate-derived ticks.',
  'Own SDAP adds QFI-tagged UL GTP forwarding, per-PDU-session TUN lifecycle and mapping updates. These introduce no fixed reordering wait; current sole active LCID4 remains DRB1/QFI1.',
  'SR period selection differs only unused formal argument; common current 30kHz TDD branch remains sl10. BSR sf5/sf80 unchanged.'
 ],
 'mechanism':[
  'RLC AM nr_rlc_entity_am.c:223-232 delivers each fully reassembled SDU immediately even when earlier RLC SN missing; PDCP provides in-order delivery.',
  'RLC segment_already_received:95 and sdu_full:118 reject repeated bytes/already-delivered SDUs; recv:810 rejects old receive-window SN. Ordinary RLC retransmission should not duplicate an already-delivered PDCP COUNT.',
  'PDCP nr_pdcp_entity.c:164-200 buffers future COUNT, drains only contiguous prefix and starts t-Reordering when rx_deliv<rx_next.',
  'PDCP check_t_reordering:393-448 advances across gaps after configured deadline and delivers buffered later packets. Delayed recovered original at line145-149 is then discarded because COUNT<rx_deliv.',
  'A missed RLC STATUS or slow RLC retransmission can therefore turn otherwise eventually-recovered radio data into TCP loss; UL analogue may delay ACKs through gNB PDCP. This mechanism is present in vendor too and depends on present loss/delay distribution.'
 ],
 'config_only_200ms_plan':{
  'fragment':'pdcp = { drb = { t_reordering = "ms200"; }; };',
  'placement':'Top level of gNB run.conf, not inside gNBs list; replace existing value if a pdcp.drb block is present rather than create duplicate block.',
  'baseline':'Same NEA2, RLC AM/timers, RF/gain/worker/pipeline and logging profile. Only pdcp.drb.t_reordering 100->200.',
  'scope':'All DRBs created from global config, gNB uplink receiver and UE downlink receiver; no SRB changes.',
  'registered_path':'gnb_paramdef.h1031 CONFIG_STRING_NR_PDCP_DRB=pdcp.drb;1045-1051 t_reordering uses config_checkstr_assign_integer with exact values table.',
  'enum':'nr_pdcp_configuration.h22-34: ms100=100 at ASN.1 index14, ms200=200 at index19; asn1_utils.c ENCODE_DECODE uses same table.',
  'parser_to_air':['gnb_config.c1269-1278 and2453 read config into rrc->pdcp_config','rrc_gNB_radio_bearers.c627 copies into DRB;304 stores struct','rrc_gNB.c458 -> nr_rrc_build_pdcp_config_ie; rrc_gNB_asn1.c16 constructs t_Reordering','UE rrc_UE.c728-750 receives DRB pdcp_Config into nr_pdcp_add_drb; nr_pdcp_oai_api.c575-576 decodes,610 passes to entity; nr_pdcp_entity.c753 stores timer'],
  'UE_actual_receive_verification':{'existing_flag':'--log_config.ASN1_debug 1','registration':'log.h95 stringifies ASN1; log.h301 format %s_debug; log.c388-397 bool registration under log_config;418 applies masks','observation':'UE rrc_UE.c759-761 dumps the received RadioBearerConfig. Require DRB identity1 with <t-Reordering><ms200/></t-Reordering> plus Added DRB1 and successful attach. Also identify DRB2/3 if present. Do not mistake a configured text file for a receive observation.','measurement_caution':'ASN1 debug dumps additional initial RRC/SIB messages. Use separate short attach validation or same debug setting in both measurement arms; it is not zero-overhead. Current INFO logs alone do not expose timer value.'},
  'offline_test':'bearer_config_parser_test.json: real libconfig + exact registered table ASan/UBSan PASS, wrong nesting and invalid enum rejected. This is not an end-to-end OAI/UE runtime verification.',
  'measure':['60s TCP goodput/retransmissions and RTT distribution','both roles late PDCP discard counts/unique COUNT/groups','same PHY HARQ, DTX, MCS and packet-drop conditions','queue byte high water and residence if a later low-rate diagnostic is authorized; not available from current INFO logs'],
  'prediction':'Late discard/TCP retransmissions may decrease when recovery finishes between100 and200ms; HOL RTT/memory can increase. A throughput increase is not guaranteed. Never use infinity as this first test.'
 },
 'separate_RLC_candidates':[
  {'fragment':'rlc = { drb_am = { t_poll_retransmit = "ms20"; }; };','baseline':'45ms','mechanism':'check_t_poll_retransmit:1860 sets force_poll after unanswered poll; when send buffer empty/window-stalled, moves oldest unacknowledged SDU from wait to retransmit list. Faster feedback recovery may prevent crossing PDCP deadline. It is not a guarantee to retransmit all outstanding SDUs every20ms.','cost':'More polling/redundant RLC traffic under slow but successful HARQ. Test separately after PDCP experiment.'},
  {'fragment':'rlc = { drb_am = { t_status_prohibit = "ms5"; }; };','baseline':'15ms','mechanism':'status_to_report:1454-1460 permits pending STATUS sooner; can reduce UL STATUS feedback waiting.','cost':'More UL STATUS/PUSCH use; only helps if prohibit is actually binding.'},
  {'fragment':'rlc = { drb_am = { t_reassembly = "ms5"; }; };','baseline':'15ms','mechanism':'check_t_reassembly:1948-1970 reports missing SDUs sooner.','cost':'May NACK before normal HARQ recovery and cause redundant retransmission; lower priority without expiry evidence.'}
 ],
 'security_difference':{'current':'trace132 log explicitly selects ciphering2/integrity2; config NEA2/drb_ciphering=yes.','supplier_existing':'273PRB.dpdk.conf NEA0/drb_ciphering=yes.','historical_limit':'Preserved Nov3 radio excerpts did not contain selected-security line; temporary run.conf is gone. Do not assert actual Nov3 negotiation from present file alone.','prior_comparison':'Read-only scan of current isolated own gNB private/*/run.conf found no NEA0 cases; no valid recent matched NEA0 baseline identified. Old original-hardware NEA2 achieved>100Mbps per handover, so NEA2 has no universal100Mbps cap.','next':'Parent may run existing --security nea0 single-factor later; present CPU averages low, so difference alone is not root-cause proof.'},
 'artifacts':['pdcp_late_vs_tcp.json','bearer_config_parser_test.json','bearer_source_*/manifest.json','bearer_config_source_gnb/manifest.json','bearer_diffs/*']
}
(OUT/'bearer_reordering_audit.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps({'counts':{k:{'TCP':v['TCP_sender_retransmits'],'UE_late':v.get('role',{}).get('ue',{}).get('late_no_buffer_duplicate'),'Mbps':round(v['receiver_mbps'],3)}for k,v in counts.items()},'report':str(OUT/'bearer_reordering_audit.json')},indent=2))
