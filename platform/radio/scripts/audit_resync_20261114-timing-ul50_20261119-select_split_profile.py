"""Declare the native physical-core split before the long acceptance run."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
A = Path(__file__).resolve().parent
backup = A/'profile_before_split'
backup.mkdir(exist_ok=False)
for name in ('robot-uplink-profile.json', 'selected-manifest-fields.json'):
    (backup/name).write_bytes((A/name).read_bytes())
(backup/'run_robot_uplink.py').write_bytes((ROOT/'run_robot_uplink.py').read_bytes())
profile = json.loads((A/'robot-uplink-profile.json').read_bytes())
assert '--gnb-tpool-split' not in profile['arguments']
profile['arguments'].append('--gnb-tpool-split')
profile['purpose'] = 'Selected real-air UL profile with native gNB workers on separate physical cores. Stable50Mbps remains subject to unchanged receiver-window acceptance.'
expected = json.loads((A/'selected-manifest-fields.json').read_bytes())
assert expected['gnb']['experiment_options']['gnb_tpool_split'] is False
expected['gnb']['experiment_options']['gnb_tpool_split'] = True
cmd = expected['gnb']['command']
i = cmd.index('--thread-pool') + 1
assert cmd[i] == '14,15'
cmd[i] = '14,3'
hashes = {}
for name, obj in [('robot-uplink-profile.json', profile), ('selected-manifest-fields.json', expected)]:
    raw = (json.dumps(obj, indent=2)+'\n').encode()
    (A/name).write_bytes(raw)
    hashes[name] = hashlib.sha256(raw).hexdigest()
p = ROOT/'run_robot_uplink.py'
s = p.read_text()
for old, new in [('4ec09afbaad4ed13c0e998e2fd8dbc6881d4dd90dbb5c445d629d2e5e0b27cfe', hashes['robot-uplink-profile.json']),
                 ('109722c496976c4d37b967cc3b1ee41449a048519d3d92e7c17740d33416873d', hashes['selected-manifest-fields.json'])]:
    assert s.count(old) == 1
    s = s.replace(old, new)
p.write_text(s, newline='\n')
(A/'split-profile-revision.json').write_text(json.dumps({'changed': ['gNB native thread-pool14,15 ->14,3', 'gnb_tpool_split false ->true'], 'RF_unchanged':True, 'hashes':hashes, 'baseline_backup':str(backup.relative_to(ROOT))}, indent=2)+'\n')
state = ROOT/'audit_resync_20261114/ACTIVE_STATE.json'
v = json.loads(state.read_bytes())
v.update(radio_state='RFoff;287collected;finegain adapter restored;split longrun prepared', local_exec_session=None,
    ue_adapter_sha256='5001cd76c54cb11b6bd844f88b66f8752bc9338e88b742606f233af300e1fe95',
    current_acceptance='287realUL55.000430Mbps/60.054338s4retx; stable50longrun still pending.28244.155240Mbps900s preserved.',
    next='900s native split14,3 with restored baselineTXfactor16; cancel fine14/12 trials')
state.write_text(json.dumps(v, indent=2)+'\n')
print(json.dumps(hashes))
