"""Extract only non-sensitive counters and hashes from the local RF logs."""
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
RECENT = HERE.parent / 'private_snapshots/recent'
TEMP = re.compile(rb'ctrl_recv: temp=(\d+); (\d+),(\d+)')

def temps(s):
    return [list(map(int,row)) for row in TEMP.findall(s)]

def compile_case(folder):
    raw = {host:(folder/host/'radio.log').read_bytes() for host in ('ue','gnb')}
    u, g = raw['ue'],raw['gnb']
    gnb = json.loads((folder/'gnb/manifest.json').read_bytes())
    conf, = [digest for path,digest in gnb['files'].items() if path.endswith('/run.conf')]
    controls = [json.loads(row) for row in re.findall(rb'DPDKRF_UE_CONTROL_STATE (\{[^\r\n]+\})', u)]
    ack = re.findall(rb'CTRL_ACK req=(\d+) expected=(\d+)',g)
    case = folder.name
    control = json.loads((HERE.parent/'evidence'/(case+'-control')/'outcome.json').read_bytes())
    result = {
        'name':case,'gnb_config_sha256':conf,
        'control_run_cleanup':control.get('cleanup'),
        'gnb_prach_dtx_threshold_x10':gnb.get('ul_capacity_profile',{}).get('prach_dtx_threshold_x10',120),
        'gnb_matched_ack':sum(a==b for a,b in ack),
        'gnb_core_setup_response':g.count(b'NGSetupResponse'),
        'gnb_ra_started':g.count(b'Initiating RA procedure'),
        'ue_control':[{k:x[k] for k in ('state_verified','queued_target','completed','attempts','retries')} for x in controls],
        'ue_temperature_fields':temps(u),
        'ue_initial_sync':u.count(b'Initial sync successful'),
        'ue_valid_broadcast':u.count(b'BLIND_SSB_CRC_OK'),
        'ue_prach_placed':u.count(b'PRACH [UE 0] in frame.slot'),
        'ue_rar_failed':u.count(b'RAR reception failed'),
        'ue_write_failed':u.count(b'Failed to write to RF'),
        'ue_pdu_accepted':u.count(b'Received PDU Session Establishment Accept'),
        'sha256':{k:hashlib.sha256(v).hexdigest() for k,v in raw.items()}}
    return result

if __name__ == '__main__':
    prefix='ulcap_move7m_1219_'
    history=[]
    for f in RECENT.glob('*/ue/radio.log'):
        if f.parent.parent.name.startswith(prefix):
            continue
        with f.open('rb') as stream:
            first=temps(stream.read(262144))[:1]
        history.extend(first)
    report={'user_estimated_separation_m':7,
            'historical_first_temperature_readings':len(history),
            'historical_first_reading_maxima':[max(x) for x in zip(*history)],
            'temperature_order':['Zynq','9371-A','9371-B'],
            'scope':'Raw board readings only, no operating limit inferred. UE PRACH placement does not establish RF delivery.',
            'cases':[compile_case(RECENT/(prefix+key)) for key in ('ul01','ra70_ul02','ra70_diag03','ra70_diag04')]}
    (HERE/'initial.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    for row in report['cases']:
        print(row['name'],row['gnb_matched_ack'],row['gnb_prach_dtx_threshold_x10'],row['ue_initial_sync'],
              row['ue_prach_placed'],row['ue_rar_failed'],row['gnb_ra_started'],row['ue_pdu_accepted'],row['control_run_cleanup'])
