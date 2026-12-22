"""Prepare one local profile preview; never edit the real launcher or contact hosts."""
from pathlib import Path
import difflib
import hashlib
import json

A = Path(__file__).resolve().parent
ROOT = A.parents[2]
source = ROOT / 'run_communication_profile.py'
raw = source.read_bytes()
old = raw.decode('utf-8').replace('\r\n', '\n')
new = old
changes = [
    ("            'dl_mcs_ceiling':getattr(args,'mcs_ceiling',19),\n",
     "            'dl_mcs_ceiling':getattr(args,'mcs_ceiling',19),\n"
     "            'pdcp_reordering_ms':getattr(args,'pdcp_reordering_ms',100),\n"),
    ("    p.add_argument('--gnb-ldpc-iterations',type=int,choices=[8,16])\n",
     "    p.add_argument('--gnb-ldpc-iterations',type=int,choices=[8,16])\n"
     "    p.add_argument('--pdcp-reordering-ms',type=int,choices=[100,200],default=100,help='Explicit PDCP reordering timer; 200ms permits longer gap waiting and is reported separately')\n"),
    ("          '--pdcp-reordering-ms','100',\n",
     "          '--pdcp-reordering-ms',str(a.pdcp_reordering_ms),\n"),
]
for before, after in changes:
    assert new.count(before) == 1, before
    new = new.replace(before, after)
compile(new, 'preview-profile', 'exec')
(A / 'run_communication_profile.before.py').write_text(old, encoding='utf-8', newline='\n')
(A / 'run_communication_profile.py').write_text(new, encoding='utf-8', newline='\n')
patch = ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
    fromfile='a/run_communication_profile.py', tofile='b/run_communication_profile.py'))
(A / 'profile-pdcp-reordering.patch').write_text(patch, encoding='utf-8', newline='\n')
sha = lambda data: hashlib.sha256(data).hexdigest()
delivery = {
    'schema': 1,
    'scope': 'Local preview only; no root launcher, host, binary, configuration or RF mutation.',
    'source': str(source),
    'source_raw_sha256': sha(raw),
    'source_lf_sha256': sha(old.encode()),
    'preview_lf_sha256': sha(new.encode()),
    'patch_sha256': sha(patch.encode()),
    'changed_files': ['run_communication_profile.py'],
    'default': 100,
    'choices': [100, 200],
    'acceptance_field': 'pdcp_reordering_ms',
    'acceptance_field_scope': 'Selected profile timer. Actual RRC/DRB verification remains in the existing controller/recovery gates; this added field alone is not proof of network state.',
    'tradeoff': '200ms increases the configured reordering wait budget from100ms to200ms; it does not promise every packet incurs100ms extra delay or establish throughput gain.',
    'existing_recovery': 'recovery_probe.py replays original supervisor arguments and selects the PDCP_EPOCH expected_ms from --pdcp-reordering-ms; no recovery edit is needed.',
    'tests': 'pending',
}
(A / 'delivery.json').write_text(json.dumps(delivery, indent=2) + '\n', encoding='utf-8', newline='\n')
print(json.dumps(delivery))
