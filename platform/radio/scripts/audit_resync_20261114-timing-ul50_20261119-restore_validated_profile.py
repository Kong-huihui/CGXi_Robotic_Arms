"""Reject a short peak when its longrun fails and restore the44Mbps baseline."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
A = Path(__file__).resolve().parent
failed = json.loads((ROOT/'evidence/ulsplitlong288_20261119-control/robot-uplink-acceptance.json').read_bytes())
assert failed['full_window'] is True and failed['stable_UL50_passed'] is False
assert failed['receiver_mbps'] < 44
short = json.loads((ROOT/'evidence/ulrupool289_20261119-tcp/result.json').read_bytes())
assert short['full_window'] is True and short['receiver_mbps'] < 44
rejected = A/'profile_rejected_split'
rejected.mkdir(exist_ok=False)
for name in ('robot-uplink-profile.json', 'selected-manifest-fields.json'):
    (rejected/name).write_bytes((A/name).read_bytes())
    (A/name).write_bytes((A/'profile_before_split'/name).read_bytes())
(rejected/'run_robot_uplink.py').write_bytes((ROOT/'run_robot_uplink.py').read_bytes())
(ROOT/'run_robot_uplink.py').write_bytes((A/'profile_before_split/run_robot_uplink.py').read_bytes())
receipt = {'selected_case':'ulfixlong282_20261119', 'rejected_split_long':'ulsplitlong288_20261119',
           'rejected_RU_pool_short':'ulrupool289_20261119', 'stable50_achieved':False,
           'radio_binaries_unchanged':True, 'selected_gNB_thread_pool':[14,15],
           'hashes':{name:hashlib.sha256((A/name).read_bytes()).hexdigest() for name in ('robot-uplink-profile.json','selected-manifest-fields.json')},
           'reason':'55Mbps60s didnotpersist:30.65Mbps900s, nativeRU2,6trial33.12Mbps60s. Restoreprevious44.16Mbps900s configuration. Currentrepeat pending.'}
(A/'restore44-profile-receipt.json').write_text(json.dumps(receipt, indent=2)+'\n')
print(json.dumps(receipt))
