"""Generate isolated review copies and exact-context diffs; never edit root scripts."""
from pathlib import Path
import ast
import difflib
import hashlib
import json

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1]
G = '/home/yuzhuo/fix_oran/hardware_migration_20261113'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def replace_once(text, old, new):
    assert text.count(old) == 1, old[:100]
    return text.replace(old, new, 1)


readiness = json.loads((WORK / 'audit_vendor_rf/reference_readiness_gnb.json').read_text(encoding='utf-8'))
reference = readiness['manifests']['evidence/reference-gnb-source-manifest.json']
overlay = json.loads((WORK / 'audit_vendor_rf/reference_overlay_gnb_manifest.json').read_text(encoding='utf-8'))
current = json.loads((WORK / 'private_snapshots/recent/software156/gnb/manifest.json').read_text(encoding='utf-8'))
radio = {'reference-gnb/build-reference/' + k: v for k, v in reference['files'].items()
         if k not in ('liboai_device.so', 'liboai_dpdkrfdevif.so')}
radio['reference-current-io/gnb-current-v1/loader/liboai_dpdkrfdevif.so'] = overlay['output_sha256']
radio['driver-source/OAI_IF/libdpdkrf.so'] = '997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8'
assert current['files'][G + '/driver-source/OAI_IF/libdpdkrf.so'] == radio['driver-source/OAI_IF/libdpdkrf.so']
deps = {k: v for k, v in current['mapped_libraries'].items() if k.startswith(G + '/deps-haswell/')}
assert len(deps) > 100 and all(Path(k).name.startswith('librte_') for k in deps)
registry = {'root': G, 'source_head': reference['source_head'],
            'source_patch_sha256': reference['source_patch_sha256'], 'files': radio,
            'absolute_files': {**{G + '/' + k: v for k, v in radio.items()}, **deps},
            'required_maps': [G + '/' + x for x in radio if not x.endswith('libldpc_orig.so')],
            'provenance': {'reference_manifest_source': 'audit_vendor_rf/reference_readiness_gnb.json',
                           'overlay_source': 'audit_vendor_rf/reference_overlay_gnb_manifest.json',
                           'dpdk_source': 'private_snapshots/recent/software156/gnb/manifest.json'}}
raw = (json.dumps(registry, indent=2, sort_keys=True) + '\n').encode()
(HERE / 'reference_gnb_registry.json').write_bytes(raw)
helper = HERE / 'reference_gnb_live.py'
text = helper.read_text(encoding='utf-8')
import re
text, count = re.subn(r"REGISTRY_SHA256 = '[^']+'", "REGISTRY_SHA256 = '" + sha(raw) + "'", text)
assert count == 1
helper.write_text(text, encoding='utf-8', newline='\n')

changes = {}
path = 'owned_thread_snapshot.py'
original = (WORK / path).read_text(encoding='utf-8')
needle = "    name='nr-softmodem' if role=='gnb' else 'nr-uesoftmodem'\n"
addition = """    if role=='gnb' and manifest.get('experiment_options',{}).get('reference_current_io'):
        from reference_gnb_live import verify_live
        command=manifest['command'];work=Path(command[command.index('-O')+1]).parent
        proof=verify_live(root,work,manifest)
        return Path(proof['executable']),proof['executable_sha256'],command[3:]
"""
changes[path] = replace_once(original, needle, needle + addition)

path = 'audit_timing/gtp_socket_snapshot.py'
original = (WORK / path).read_text(encoding='utf-8')
needle = "    require(info['exe'] == str(ROOT / 'ran/build-dpdkrf/nr-softmodem'), 'Owned gNB executable mismatch')\n"
addition = """    if info['exe'] == str(ROOT / 'reference-gnb/build-reference/nr-softmodem'):
        from reference_gnb_live import verify_live
        proof=verify_live(ROOT,work)
        require(proof['pid']==pid and proof['start_ticks']==info['start_ticks'], 'Reference PID generation changed')
    else:
        require(info['exe'] == str(ROOT / 'ran/build-dpdkrf/nr-softmodem'), 'Owned gNB executable mismatch')
"""
changes[path] = replace_once(original, needle, addition)

path = 'run_controlled_case.py'
original = (WORK / path).read_text(encoding='utf-8')
needle = "  outcome['measurement']='started'\n"
addition = """  if '--gnb-reference' in a.radio_options:
   verified=persistent_run('gnb', 'sudo -n python3 /home/yuzhuo/fix_oran/hardware_migration_20261113/scripts/reference_gnb_live.py '+a.name, 30)
   assert verified.get('exit')==0,verified
   proof=json.loads(verified['stdout']);assert proof['verified'],proof
   outcome['reference_gnb_verification']=proof
   print('REFERENCE_GNB_CURRENT_IO_AND_PROFILES_VERIFIED',flush=True)
"""
changes[path] = replace_once(original, needle, addition + needle)

path = 'run_link_trial.py'
original = (WORK / path).read_text(encoding='utf-8')
text = replace_once(original, "p.add_argument('--no-harq-trace',action='store_true')\n",
    "p.add_argument('--gnb-reference',action='store_true',help='Registered supplier gNB/current I/O with own reliable e6 UE; requires no-MCS-ceiling and no-HARQ-trace')\n" +
    "p.add_argument('--no-mac-rate-diag',action='store_true',help='Disable rate diagnostic for matched reference control')\n" +
    "p.add_argument('--no-harq-trace',action='store_true')\n")
needle = "if a.software_fo:\n    assert a.fixed_rx_shift == 1 and not a.reference_reliable_v2\n"
addition = """if a.gnb_reference:
    assert a.no_harq_trace and a.mcs_ceiling is None, 'Reference gNB requires explicit no-HARQ-trace and no-MCS-ceiling'
    assert not a.reference_reliable_v2 and not a.software_fo and not a.gnb_reuse_rx_mbuf and not a.gnb_poll_rr
    assert a.pdcp_reordering_ms is None, 'Reference gNB keeps its original bearer configuration'
"""
text = replace_once(text, needle, needle + addition)
text = replace_once(text, "if a.reference_reliable_v2: args+=['--ue-reference','--reference-reliable-v2']\n",
    "if a.reference_reliable_v2: args+=['--ue-reference','--reference-reliable-v2']\n" +
    "if a.gnb_reference: args+=['--gnb-reference','--reference-current-io']\n" +
    "if a.gnb_reference or a.no_mac_rate_diag: args.remove('--mac-rate-diag') # Reference has no rate diagnostic.\n")
changes[path] = text

manifest = {'status': 'local_review_only_not_deployed', 'reference_gnb_live_sha256': sha(helper.read_bytes()),
            'registry_sha256': sha(raw), 'files': {}}
preview = HERE / 'preview'; preview.mkdir(exist_ok=True)
for path, changed in changes.items():
    original = (WORK / path).read_text(encoding='utf-8')
    ast.parse(changed)
    target = preview / Path(path).name; target.write_text(changed, encoding='utf-8', newline='\n')
    patch = ''.join(difflib.unified_diff(original.splitlines(True), changed.splitlines(True), fromfile='a/' + path, tofile='b/' + path))
    (HERE / (Path(path).name + '.patch')).write_text(patch, encoding='utf-8', newline='\n')
    manifest['files'][path] = {'before_sha256': sha((WORK / path).read_bytes()), 'preview_sha256': sha(target.read_bytes()),
                             'patch_sha256': sha(patch.encode()), 'root_unchanged': True}
(HERE / 'candidate-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'status': manifest['status'], 'files': list(changes), 'gate_sha256': manifest['reference_gnb_live_sha256']}))
