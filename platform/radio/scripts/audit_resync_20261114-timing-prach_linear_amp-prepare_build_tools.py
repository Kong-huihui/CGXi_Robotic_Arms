"""Derive guarded PRACH-only build from reviewed private-sync isolated builder."""
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent
BASE=HERE.parent/'sync_private_iq'
PHY=HERE.parents[1]/'phy/prach_linear_amp'
def write(p,s):p.write_text(s,encoding='utf-8',newline='\n')
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
for name in ('oai_prach_linear_amp.h','prach-linear-amp.patch','scratch-test-results.json'):
    raw=(PHY/name).read_bytes()
    if name.endswith('.json'):raw=raw.replace(b'\r\n',b'\n')
    (HERE/name).write_bytes(raw)
assert digest(HERE/'oai_prach_linear_amp.h')=='7a308018f4945ba6908b06b00a4ffcfe7c4279f5a0dd90bd80a15a3031199a18'
m=json.loads((HERE/'candidate-manifest.json').read_text(encoding='utf-8'))
for n in ('nr_prach.c','oai_prach_linear_amp.h','prach-linear-amp.patch','scratch-test-results.json'):m['assets'][n]=digest(HERE/n)
write(HERE/'candidate-manifest.json',json.dumps(m,indent=2)+'\n')
s=(BASE/'build_isolated.py').read_text(encoding='utf-8')
s=s.replace('sync-IQ','PRACH linear-amplitude').replace('ue-sync-private-iq-','ue-prach-linear-amp-')
s=s.replace('nr_initial_sync.c','nr_prach.c').replace('oai_sync_private_iq.h','oai_prach_linear_amp.h')
s=s.replace("MAIN_SHA='a2863eb67875193eab285b86802ce3d922c037f28e813604c98df57836e1332a'", "MAIN_SHA='3e7be767665a241c3ad25e91808d091774ccbb4baf9a8e742ae02487597031'")
# Use exact full hash from the authoritative prior build, never manually truncate.
prior=json.loads((BASE/'built-manifest.json').read_text(encoding='utf-8'))
assert prior['candidate_main_sha256'].startswith('3e7be767')
start=s.index("MAIN_SHA='");end=s.index("'",start+10)
s=s[:start]+"MAIN_SHA='"+prior['candidate_main_sha256']+s[end:]
extra="""
ACTIVE_ARCHIVE=R/'private/ue-sync-private-iq-20261114T093012/stage/libPHY_NR_UE.a'
ACTIVE_ARCHIVE_SHA='d7060c536d3d04d895fda5c74073d8d4dc517e98b85e61963d45b55ce72a5417'
ACTIVE_SYNC_OBJECT=R/'private/ue-sync-private-iq-20261114T093012/stage/nr_initial_sync.c.o'
ACTIVE_SYNC_SHA='3866aa4f25cc3d9542d932798ec5ed9de56fa479591a4830d3950027ce847ce2'
"""
s=s.replace("LOWER=R/",extra+"\nLOWER=R/",1)
s=s.replace("    assert sha(B/'nr-uesoftmodem')==MAIN_SHA", "    assert sha(B/'nr-uesoftmodem')==MAIN_SHA\n    assert sha(ACTIVE_ARCHIVE)==ACTIVE_ARCHIVE_SHA and sha(ACTIVE_SYNC_OBJECT)==ACTIVE_SYNC_SHA")
s=s.replace("    args[1:1]=['-iquote',str(SOURCE.parent)]", "    args[1:1]=['-iquote',str(SOURCE.parent),'-I',str(A/'include')]" )
s=s.replace("        for name in ('nr_prach.c','oai_prach_linear_amp.h','scale_fixture.c'):shutil.copyfile(A/name,stage/name)","        for name in ('nr_prach.c','oai_prach_linear_amp.h'):shutil.copyfile(A/name,stage/name)")
lo=s.index("        fixture=stage/'scale_fixture'")
hi=s.index("        state['commands'].append(bounded_command(operation,'baseline-compile'",lo)
s=s[:lo]+"        state['prior_actual_generator_validation']=json.loads((A/'scratch-test-results.json').read_text())\n"+s[hi:]
s=s.replace("link_args(inv,stage,B/'libPHY_NR_UE.a',base/'nr-uesoftmodem')", "link_args(inv,stage,ACTIVE_ARCHIVE,base/'nr-uesoftmodem')")
s=s.replace("archive=stage/'libPHY_NR_UE.a';shutil.copyfile(B/'libPHY_NR_UE.a',archive)","archive=stage/'libPHY_NR_UE.a';shutil.copyfile(ACTIVE_ARCHIVE,archive)")
s=s.replace("['ar','p',str(B/'libPHY_NR_UE.a'),member]", "['ar','p',str(ACTIVE_ARCHIVE),member]")
s=s.replace("        state['archive_members']=member_rows", "        assert member_rows['nr_initial_sync.c.o']['after']==ACTIVE_SYNC_SHA\n        state['archive_members']=member_rows\n        state['active_private_sync_archive_preserved']=True")
s=s.replace("        assert 'DPDKRF_UE_SYNC_IQ_GAIN gain=2 samples=' in strings", "        assert 'DPDKRF_UE_SYNC_IQ_GAIN gain=2 samples=' in strings\n        assert 'DPDKRF_PRACH_LINEAR_AMP' in strings")
s=s.replace("'assets':assets['assets'],'protected':inv['protected']", "'assets':assets['assets'],'active_phy_archive_before_sha256':ACTIVE_ARCHIVE_SHA,'protected':inv['protected']")
# Assets remain private. Header lookup is controlled and validated before compiling.
s=s.replace("    protected(inv)\n    cmds=", "    assert sha(A/'include/common/utils/oai_prach_linear_amp.h')==manifest['assets']['oai_prach_linear_amp.h']\n    protected(inv)\n    cmds=")
write(HERE/'build_isolated.py',s)
t=(BASE/'run_build_authorized.py').read_text(encoding='utf-8')
t=t.replace('sync_private_iq_assets_','prach_linear_amp_assets_').replace('ue-sync-private-iq-','ue-prach-linear-amp-')
t=t.replace("'nr_initial_sync.c','oai_sync_private_iq.h','scale_fixture.c','sync-private-iq.patch'", "'nr_prach.c','oai_prach_linear_amp.h','scratch-test-results.json','prach-linear-amp.patch'")
t=t.replace("print(json.dumps(result))", "inc=p/'include/common/utils';inc.mkdir(parents=True)\n(inc/'oai_prach_linear_amp.h').write_bytes((p/'oai_prach_linear_amp.h').read_bytes())\nprint(json.dumps(result))")
t=t.replace("'manifest.json','fixture-run.log','candidate-compile.log','candidate-link.log'", "'manifest.json','baseline-compile.log','baseline-link.log','candidate-compile.log','candidate-link.log'")
write(HERE/'run_build_authorized.py',t)
print(json.dumps({'prepared':True,'main_sha':prior['candidate_main_sha256'],'assets':m['assets']},indent=2))
