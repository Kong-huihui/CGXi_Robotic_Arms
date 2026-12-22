"""Cold, local-only audit of a completed x8 native5DL4UL TCP case."""
from pathlib import Path
import argparse,importlib.util,json,sys
from types import SimpleNamespace

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT))
from run_communication_profile import evaluate_acceptance

def main(case):
    data=ROOT/'evidence'/(case+'-tcp');control=ROOT/'evidence'/(case+'-control')
    result=json.loads((data/'result.json').read_text(encoding='utf-8'))
    outcome=json.loads((control/'outcome.json').read_text(encoding='utf-8'))
    args=SimpleNamespace(case=case,seconds=result['requested_seconds'],direction='ul',congestion=result['congestion'],
        recovery_cycles=0,gnb_rx_burst_limit=64,gnb_rx_digital_shift=3,gnb_ul_outcome_diag=True,
        force_ul_64qam=True,tdd_profile='dl5ul4',prach_linear_amp=128,mcs_ceiling=17,
        pdcp_reordering_ms=100,fo_phase_continuous=True,ul_lower_band_only=True)
    profile=evaluate_acceptance(result,outcome,args,ROOT/'evidence')
    profile['evaluation_phase']='after_stop_local_only'
    (control/'profile-acceptance.json').write_text(json.dumps(profile,indent=2)+'\n',encoding='utf-8')
    source=ROOT/'audit_validity_20261114/analyze_service_window.py'
    spec=importlib.util.spec_from_file_location('service_audit',source)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    service=mod.analyze(case)
    print(json.dumps({'case':case,'receiver_mbps':result['receiver_mbps'],'profile':{k:v for k,v in profile.items()
        if k in ('acceptance_passed','valid_full_window','cleanup_verified','gnb_rx_burst_final_verified','ul_table_live_and_final_verified','tdd_received_verified')},'service':service}))
    return profile['acceptance_passed']

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('case');a=p.parse_args()
    assert a.case and all(c.isalnum() or c in '-_' for c in a.case)
    sys.exit(0 if main(a.case) else 2)
