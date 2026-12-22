"""Summarize retained runtime statistics without leaking complete logs/configs."""
from pathlib import Path
import re,json,collections,statistics,hashlib
root=Path(__file__).resolve().parents[1]
source=root/'private_snapshots/historical-runtime-20261103/gnb_mac_measurements.txt'
raw=source.read_bytes();text=raw.decode(errors='replace')
pattern=re.compile(r'dlsch_rounds (\d+)/(\d+)/(\d+)/(\d+), dlsch_errors (\d+), pucch0_DTX (\d+) \(SNR ([\d.-]+)([+-][\d.]+) dB\), BLER ([\d.]+) MCS \((\d+)\) (\d+)')
rows=[]
for number,line in enumerate(text.splitlines(),1):
 m=pattern.search(line)
 if not m:continue
 rows.append({'line':number,'rounds':list(map(int,m.group(1,2,3,4))),'errors':int(m[5]),'pucch_dtx':int(m[6]),'pucch_snr':float(m[7]),'filtered_dl_bler':float(m[9]),'table':int(m[10]),'mcs':int(m[11])})
assert len(rows)==222 and {r['table']for r in rows}=={0}
heavy=[]
for previous,row in zip(rows,rows[1:]):
 delta=row['rounds'][0]-previous['rounds'][0]
 if delta>=500:heavy.append(dict(row,delta_new_attempts=delta,delta_first_retx=row['rounds'][1]-previous['rounds'][1]))
def stats(items):
 return {'samples':len(items),'mcs_counts':dict(sorted(collections.Counter(x['mcs']for x in items).items())),
  'filtered_dl_bler_min_median_max':[min(x['filtered_dl_bler']for x in items),statistics.median(x['filtered_dl_bler']for x in items),max(x['filtered_dl_bler']for x in items)],
  'pucch_snr_min_max':[min(x['pucch_snr']for x in items),max(x['pucch_snr']for x in items)]}
report={'source':'gnb_mac_measurements.txt','source_sha256':hashlib.sha256(raw).hexdigest(),
 'retained_dl_statistics':stats(rows),'heavy_adjacent_records':stats(heavy),
 'heavy_definition':'Adjacent retained record has >=500 additional round0 attempts; no timestamps, so not asserted to be exact TCP wall windows.',
 'heavy_first_retx_ratio':sum(x['delta_first_retx']for x in heavy)/sum(x['delta_new_attempts']for x in heavy),
 'actual_table_evidence':'All222 retained DL rows say MCS(0); supplier main.c:215 prints UE->current_DL_BWP.mcsTableIdx. Table0 MCS28 maps Qm6/code-rate948/1024 in actual supplier nr_mac_common.c Table_51311.',
 'historical_force256':'Runtime startup says256QAM may be on, corresponding to force_256qam_off=false in gnb_config. Actual table0 throughout proves the200Mbps result did not use256QAM.',
 'current_force64':'Current e6 run passes force_256qam_off=1 and table0. This removes negotiation of table1 but does not remove the historical table0/MCS28 ceiling.',
 'missing_fields':{'cqi':not bool(re.search(r'\bCQI\b',text)),'ri':not bool(re.search(r'\bRI\b',text)),'per_tb_layers':not bool(re.search(r'layer|rank',text,re.I))},
 'reason_no_cqi_claim':'Runtime had CSI-RS0/reporttype0(ssb_rsrp); no CQI/RI line captured. Configured1TX/1RX is recorded separately; cannot invent per-TB rank telemetry.',
 'snr_caution':'dlsch line SNR is nr_mac_get_snr(&sched_ctrl->pucch_pc), i.e.UL PUCCH power-control SNR, notUE DL PDSCH SNR. UE PSS correlation scores and our later PSS/SSS residual SNR have different normalization; no valid direct historical DL SNR delta is available.',
 'interpretation':'Historical table0/MCS28 is much higher rate than current20/21; a256QAM or two-layer difference does not explain the gap. Current MCS21 decode cliff can still arise from effective SINR, quantization, timing/channel estimation or transport impairment; this audit does not choose among them.',
 'rows':rows}
(root/'audit_vendor_rf/historical_mcs_table_audit.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:report[k]for k in ['retained_dl_statistics','heavy_adjacent_records','heavy_first_retx_ratio','missing_fields']}))
