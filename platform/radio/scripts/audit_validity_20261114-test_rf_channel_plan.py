"""Frequency-plan regressions on real retained templates and control replies."""
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import rf_channel_plan as plan
from verify_ue_control import verify
from ue_software_fo import verify_nominal_log


def main():
    from remote_ops import connect
    cache=Path('private_snapshots/rf_channel_plan');cache.mkdir(parents=True,exist_ok=True)
    client=connect('gnb')
    try:
        sftp=client.open_sftp()
        for name in ('gnb-273-nea0.conf','gnb-273-nea2.conf'):
            sftp.get('/home/yuzhuo/fix_oran/hardware_migration_20261113/configs/'+name,str(cache/name))
    finally:client.close()
    tests=[]
    for filename in cache.glob('*.conf'):
        before=filename.read_text();after=plan.configure_gnb(before)
        assert plan.validate_gnb(after)==plan.values()
        # Actual active parameters: only the two absolute frequency anchors differ.
        import re
        active=lambda t:dict(re.findall(r'(?m)^\s*([A-Za-z_][A-Za-z_0-9]*)\s*=\s*([^;\n]+);',t))
        old=active(before);new=active(after)
        changed=[key for key in old if old[key]!=new.get(key)]
        assert set(changed)=={'absoluteFrequencySSB','dl_absoluteFrequencyPointA'},changed
        tests.append({'template':filename.name,'before_sha256':hashlib.sha256(filename.read_bytes()).hexdigest(),
                      'after_sha256':hashlib.sha256(after.encode()).hexdigest(),'only_changed_active_fields':changed})
        narrow=plan.configure_gnb(before,plan.NAMES[1]);narrow_values=plan.validate_gnb(narrow,plan.NAMES[1])
        narrow_changed=[key for key in old if old[key]!=active(narrow).get(key)]
        assert set(narrow_changed)=={'dl_absoluteFrequencyPointA','dl_carrierBandwidth','ul_carrierBandwidth',
                                    'initialDLBWPlocationAndBandwidth','initialULBWPlocationAndBandwidth'}
        assert narrow_values['nominal_hz']==plan.LEGACY_NOMINAL and narrow_values['prbs']==217
        assert narrow_values['channel_lower_hz']==3309380000 and narrow_values['ssb_start_subcarrier']==1152
        tests[-1]['diagnostic_80mhz_changed_fields']=narrow_changed
        for bad in [before+'\ndl_absoluteFrequencyPointA=620016;\n',before.replace('= 620016;','= 620017;'),after]:
            try:plan.configure_gnb(bad)
            except AssertionError:pass
            else:raise AssertionError('Bad/stale source plan accepted')
    for nominal in (plan.LEGACY_NOMINAL,plan.NOMINAL):
        state={'rx_hz':nominal,'tx_hz':nominal,'rate':1,'rx_gain':[30]*4,'tx_att':[0]*4,'trigger':31}
        log='DPDKRF_UE_CONTROL_STATE '+json.dumps({'phase':'startup','expected':state,'observed':state,
             'state_verified':True,'mismatch_mask':0,'queued_target':6,'completed':6})+'\n'
        log+='DPDKRF_RX_SCALE shift=1\nGot synch: hw_slot_offset 0, carrier off -613 Hz\n'
        assert verify_nominal_log(log,verify,nominal_hz=nominal)['state_verified']
        other=plan.NOMINAL if nominal==plan.LEGACY_NOMINAL else plan.LEGACY_NOMINAL
        assert not verify_nominal_log(log,verify,nominal_hz=other)['state_verified']
        assert not verify_nominal_log(log.replace(str(nominal),'49140000'),verify,nominal_hz=nominal)['state_verified']
    result={'passed':True,'real_templates':tests,'channel_plan':plan.values(),'diagnostic_80mhz_plan':plan.values(plan.NAMES[1]),
            'controls':'Old/new matching targets pass; cross-plan and49.14MHz targets fail',
            'live_RF_tested':False}
    Path('audit_validity_20261114/rf_channel_plan_tests.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))


if __name__=='__main__':main()
