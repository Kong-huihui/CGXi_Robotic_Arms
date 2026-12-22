"""Bind reviewed installer to the completed isolated PRACH build. No network."""
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent;BASE=HERE.parent/'sync_private_iq'
assert not (HERE/'install_candidate.py').exists(),'Reviewed FO installer already exists; preserve its additional registry protection rather than regenerating over it.'
state=json.loads((HERE/'built-manifest.json').read_text(encoding='utf-8'))
assert state['status']=='isolated_built_not_installed' and state['active_private_sync_archive_preserved']
op=state['operation'];opname=Path(op).name
mh=hashlib.sha256((HERE/'built-manifest.json').read_bytes()).hexdigest()
old=json.loads((BASE/'built-manifest.json').read_text(encoding='utf-8'))
def transform(s):
    pairs=[('ue-sync-private-iq-20261114T093012',opname),
           ('5f4648963db437ee3b65df4d445c8db6b6ac7bbc961b2457b10442bffd6cde07',mh),
           ('38c6021ed0faf4f9b2d30579516e424e98c22302aef129214de9c70fe49a1297',state['source_before_sha256']),
           ('a2863eb67875193eab285b86802ce3d922c037f28e813604c98df57836e1332a',state['production_main_before']),
           ('40d8a6e3e2b4aa5f0893c19bfd351893d9b051f6a340b1436d020898c0c01391',state['source_candidate_sha256']),
           ('5d6e637fc1921b603f2b379a367637eaebe6cc5aabbf2e7a1bc876161908a6f6',state['candidate_header_sha256']),
           ('3e7be767665a241c3ad25e91808d091774ccbb4baf9b4a8e742ae02487597031',state['candidate_main_sha256']),
           ('nr_initial_sync.c','nr_phy_common.c'),('oai_sync_private_iq.h','oai_fo_phase_continuous.h'),
           ('sync-private IQ','FO cumulative block-phase'),('.sync-private-new','.fo-continuous-new')]
    # Placeholder substitution prevents old-before main 3e becoming new main accidentally.
    for i,(a,b) in enumerate(pairs):s=s.replace(a,'@@REPLACE_'+str(i)+'@@')
    for i,(a,b) in enumerate(pairs):s=s.replace('@@REPLACE_'+str(i)+'@@',b)
    return s
def write(n,s):(HERE/n).write_text(s,encoding='utf-8',newline='\n')
s=transform((BASE/'install_candidate.py').read_text(encoding='utf-8'))
s=s.replace("HEADER=SOURCE.with_name('oai_fo_phase_continuous.h')", "HEADER=R/'ran/common/utils/oai_fo_phase_continuous.h'")
s=s.replace("    assert state['protected_unchanged']", "    assert state['active_private_sync_archive_preserved']\n    assert state['protected_unchanged']",1)
s=s.replace("'default_gain':1", "'default_algorithm':'original_quantized_block_oscillator', 'enabled_values':[1]")
s=s.replace('ran/openair1/PHY/NR_UE_TRANSPORT/nr_phy_common.c','ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c')
s=s.replace("OP/'stage/libPHY_NR_UE.a'","OP/'stage/libnr_phy_common.a'")
s=s.replace("    return state\n\ndef protected","    assert sha(OP/'stage/libPHY_NR_UE.a')==state['active_phy_archive_before_sha256']\n    assert state['active_prach_logic_preserved']\n    return state\n\ndef protected")
write('install_candidate.py',s)
write('run_install_authorized.py',transform((BASE/'run_install_authorized.py').read_text(encoding='utf-8')))
t=transform((BASE/'test_install_guards.py').read_text(encoding='utf-8'))
t=t.replace("m.HEADER=m.SOURCE.with_name('oai_fo_phase_continuous.h');m.EXE=m.B/'nr-uesoftmodem'", "m.HEADER=root/'ran/common/utils/oai_fo_phase_continuous.h';m.HEADER.parent.mkdir(parents=True);m.EXE=m.B/'nr-uesoftmodem'")
t=t.replace("'active_resync_logic_preserved':True", "'active_private_sync_archive_preserved':True,'active_prach_logic_preserved':True,'active_resync_logic_preserved':True")
t=t.replace("(m.OP/'stage/libPHY_NR_UE.a').write_bytes(b'isolated archive')","(m.OP/'stage/libPHY_NR_UE.a').write_bytes(b'active PHY archive')\n        (m.OP/'stage/libnr_phy_common.a').write_bytes(b'isolated archive')")
t=t.replace("'candidate_archive_sha256':m.sha(m.OP/'stage/libPHY_NR_UE.a')","'active_phy_archive_before_sha256':m.sha(m.OP/'stage/libPHY_NR_UE.a'), 'candidate_archive_sha256':m.sha(m.OP/'stage/libnr_phy_common.a')")
t=t.replace("(m.OP/'stage/libPHY_NR_UE.a').write_bytes(b'foreign archive')","(m.OP/'stage/libnr_phy_common.a').write_bytes(b'foreign archive')")
write('test_install_guards.py',t)
print(json.dumps({'operation':op,'build_manifest_sha256':mh,'helper_sha256':hashlib.sha256((HERE/'install_candidate.py').read_bytes()).hexdigest(),'production_changed':False},indent=2))
