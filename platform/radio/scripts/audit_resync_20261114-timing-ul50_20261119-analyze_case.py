"""Summarize complete UL experiments, retaining all measured intervals and errors."""
from pathlib import Path
import json,re,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(HERE))
from analyze_tx_bins import one as tx_bins
from analyze_tcp_windows import summarize
source=HERE.parent/'ul_bler_preview/compare_233_234.py'
ns={'__file__':str(source)}
exec(compile(source.read_text().split('\nrows=[one(case)',1)[0],str(source),'exec'),ns)

for case in sys.argv[1:]:
    result=ns['one'](case)
    (HERE/(case+'-metrics.json')).write_text(json.dumps(result,indent=2)+'\n')
    windows=summarize(case);obs=tx_bins(case)
    (HERE/(case+'-tx-bins.json')).write_text(json.dumps(obs,indent=2)+'\n')
    gnb=(ROOT/'private_snapshots/recent'/case/'gnb/radio.log').read_text()
    ue=(ROOT/'private_snapshots/recent'/case/'ue/radio.log').read_text()
    p=result['periodic_requested_window'];w=result['process_UL_cold_export']['windows']['after5000']
    answer={'case':case,'receiver_mbps':windows['receiver_mbps'],'seconds':windows['seconds'],
        'full_window':result['full_window'],'tcp_retransmits':windows['tcp_retransmits'],
        'zero_receiver_intervals':windows['zero_byte_intervals'],'worst60reports':windows['minimum_rolling_60_interval_window'],
        'MCS_counts':p['mcs_counts'],'PRB_counts':p['prb_counts'],'SNR_dB':p['snr_db'],
        'after5000_first_tx_failure_fraction':w['first_tx_failure_fraction'],
        'after5000_round0_phases':w['round0_phase'],'NIC_deltas':result['active_NIC_deltas'],
        'TX_saturation':{'factor':obs['factor'],'clipped_component_fraction':obs['clipped_component_fraction']},
        'gNB_native_TDAs':re.findall(r'TDA index \d+: start \d+ length \d+ k2 \d+',gnb),
        'UE_process_events':{k:ue.count(k) for k in ['Starting sync detection','Error decoding PBCH','Assertion (','T310 expired','Going to IDLE','RX alignment']},
        'scope':'Receiver statistics include full traffic window; firstTxCRC counters are process-after5000 scope, not isolated TCP window. TX saturation includes idle samples; not calibratedRF.'}
    (HERE/(case+'-summary.json')).write_text(json.dumps(answer,indent=2)+'\n')
    print(json.dumps({k:v for k,v in answer.items() if k!='after5000_round0_phases'}))
