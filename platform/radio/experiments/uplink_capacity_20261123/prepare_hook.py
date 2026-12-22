"""Generate the gNB-only launch change without rewriting the deployed SO101 profile."""
import difflib
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
original = (ROOT/'gnb_radio_before.py').read_bytes()
assert hashlib.sha256(original).hexdigest() == 'dcf3433720591b374dd5ad36c07afd2bec91d233b573e6ecdb7be6dd29930371'
source = original.decode()

def edit(old, new):
    global source
    assert source.count(old) == 1
    source = source.replace(old, new)

edit("p.add_argument('--gnb-ru-cpus',action='store_true')",
     "p.add_argument('--gnb-ru-cpus',action='store_true')\np.add_argument('--ul-capacity-profile')")
edit("  config.write_bytes(raw)\n args=['-O',str(config),",
     "  config.write_bytes(raw)\n"
     " capacity_proof=None\n"
     " if a.ul_capacity_profile is not None:\n"
     "  assert a.so101_two_al8 and not a.gnb_reference and re.fullmatch(r'ulcap_[A-Za-z0-9_]+',a.name)\n"
     "  from ul_capacity_config import configure as configure_capacity\n"
     "  derived,capacity_proof=configure_capacity(config.read_bytes(),a.ul_capacity_profile)\n"
     "  config.write_bytes(derived)\n"
     "  a.tdd_profile=capacity_proof['tdd']\n"
     " args=['-O',str(config),")
edit("bind_ul_lower_band_only(manifest,config,a.ul_lower_band_only,a.rf_plan)",
     "if a.ul_capacity_profile is not None:\n"
     " assert a.role=='gnb' and manifest['files'][str(config)]==capacity_proof['config_sha256']\n"
     " manifest['ul_capacity_profile']=capacity_proof\n"
     " manifest['experiment_options']['so101_ul_mcs_range']=capacity_proof['ul_mcs']\n"
     " manifest['experiment_options']['so101_uess_candidates']=[0,0,0,capacity_proof['al8_candidates'],0]\n"
     " if capacity_proof['max_low_prbs']!=135:a.ul_lower_band_only=False\n"
     "bind_ul_lower_band_only(manifest,config,a.ul_lower_band_only,a.rf_plan)")
compile(source,'radio_session.py','exec')
(ROOT/'gnb_radio_candidate.py').write_bytes(source.encode())
diff = difflib.unified_diff(original.decode().splitlines(keepends=True),source.splitlines(keepends=True),
                            'a/scripts/radio_session.py','b/scripts/radio_session.py')
(ROOT/'gnb-launcher.patch').write_bytes(''.join(diff).encode())
print(hashlib.sha256(source.encode()).hexdigest())
