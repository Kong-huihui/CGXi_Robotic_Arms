"""Prepare isolated common-PHY builder locally; no SSH, build or install."""
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent;BASE=HERE.parent/'prach_linear_amp';PHY=HERE.parents[1]/'phy/fo_continuous'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(name,s):(HERE/name).write_text(s,encoding='utf-8',newline='\n')
phy=json.loads((PHY/'candidate-manifest.json').read_text(encoding='utf-8'))
source=PHY/'private/preview/openair1/PHY/nr_phy_common/src/nr_phy_common.c'
assert sha(source)==phy['candidate_source_sha256']
(HERE/'nr_phy_common.c').write_bytes(source.read_bytes())
for n in ('oai_fo_phase_continuous.h','fo-phase-continuous.patch','scratch-test-results.json'):
    raw=(PHY/n).read_bytes()
    if n.endswith('.json'):raw=raw.replace(b'\r\n',b'\n')
    (HERE/n).write_bytes(raw)
assert sha(HERE/'oai_fo_phase_continuous.h')==phy['header_sha256']
assert sha(HERE/'fo-phase-continuous.patch')==phy['patch_sha256']
assets={n:sha(HERE/n) for n in ('nr_phy_common.c','oai_fo_phase_continuous.h','fo-phase-continuous.patch','scratch-test-results.json')}
for src,dst in [('candidate-manifest.json','phy-final-manifest.json'),('review-report.json','phy-review-report.json'),('real-iq-comparison.json','real-iq-comparison.json')]:
    (HERE/dst).write_bytes((PHY/src).read_bytes().replace(b'\r\n',b'\n'));assets[dst]=sha(HERE/dst)
write('candidate-manifest.json',json.dumps({'source_before_sha256':phy['baseline_source_sha256'],'source_candidate_sha256':phy['candidate_source_sha256'],'assets':assets,'scope':phy['not_changed']},indent=2)+'\n')
s=(BASE/'build_isolated.py').read_text(encoding='utf-8')
s=s.replace('PRACH linear-amplitude','continuous FO block-phase').replace('ue-prach-linear-amp-','ue-fo-continuous-')
s=s.replace("SOURCE=R/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c'", "SOURCE=R/'ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c'")
s=s.replace('nr_prach.c','nr_phy_common.c').replace('oai_prach_linear_amp.h','oai_fo_phase_continuous.h')
s=s.replace("MAIN_SHA='3e7be767665a241c3ad25e91808d091774ccbb4baf9b4a8e742ae02487597031'", "MAIN_SHA='465b03211cd612307e9a77dcd2ba30d5cadf1b5c662ba47b2d21ca8b79b7d32a'")
s=s.replace("ACTIVE_ARCHIVE=R/'private/ue-sync-private-iq-20261114T093012/stage/libPHY_NR_UE.a'", "ACTIVE_ARCHIVE=R/'private/ue-prach-linear-amp-20261114T103421/stage/libPHY_NR_UE.a'")
s=s.replace("ACTIVE_ARCHIVE_SHA='d7060c536d3d04d895fda5c74073d8d4dc517e98b85e61963d45b55ce72a5417'", "ACTIVE_ARCHIVE_SHA='c3c383bcb8efb4768891ec1677a48bfc083a21f6fd1eea2d9f2765dbb9d918d7'")
s=s.replace("LOWER=R/", "COMMON_ARCHIVE=B/'openair1/PHY/nr_phy_common/libnr_phy_common.a'\nCOMMON_LINK='openair1/PHY/nr_phy_common/libnr_phy_common.a'\n\nLOWER=R/",1)
s=s.replace("run(['ar','t','libPHY_NR_UE.a'])", "run(['ar','t',str(COMMON_ARCHIVE)])")
s=s.replace("assert args.count(NRUE_CACHE)==args.count('libPHY_NR_UE.a')==args.count('-o')==1", "assert args.count(NRUE_CACHE)==args.count('libPHY_NR_UE.a')==args.count(COMMON_LINK)==args.count('-o')==1")
s=s.replace("args[args.index('libPHY_NR_UE.a')]=str(archive)", "args[args.index('libPHY_NR_UE.a')]=str(stage/'libPHY_NR_UE.a')\n    args[args.index(COMMON_LINK)]=str(archive)")
s=s.replace("        assert sha(stage/'nr-ue.c.o')==NRUE_OBJECT_SHA", "        assert sha(stage/'nr-ue.c.o')==NRUE_OBJECT_SHA\n        shutil.copyfile(ACTIVE_ARCHIVE,stage/'libPHY_NR_UE.a')\n        assert sha(stage/'libPHY_NR_UE.a')==ACTIVE_ARCHIVE_SHA")
s=s.replace("state['prior_actual_generator_validation']", "state['prior_actual_SIMD_validation']")
s=s.replace("link_args(inv,stage,ACTIVE_ARCHIVE,base/'nr-uesoftmodem')", "link_args(inv,stage,COMMON_ARCHIVE,base/'nr-uesoftmodem')")
s=s.replace("archive=stage/'libPHY_NR_UE.a';shutil.copyfile(ACTIVE_ARCHIVE,archive)", "archive=stage/'libnr_phy_common.a';shutil.copyfile(COMMON_ARCHIVE,archive)")
s=s.replace("['ar','p',str(ACTIVE_ARCHIVE),member]", "['ar','p',str(COMMON_ARCHIVE),member]")
s=s.replace("        assert member_rows['nr_initial_sync.c.o']['after']==ACTIVE_SYNC_SHA", "        assert sha(stage/'libPHY_NR_UE.a')==ACTIVE_ARCHIVE_SHA\n        assert hashlib.sha256(subprocess.check_output(['ar','p',str(stage/'libPHY_NR_UE.a'),'nr_initial_sync.c.o'])).hexdigest()==ACTIVE_SYNC_SHA\n        assert hashlib.sha256(subprocess.check_output(['ar','p',str(stage/'libPHY_NR_UE.a'),'nr_prach.c.o'])).hexdigest()=='dd3d0e138e88c3a1c37b72941fe3d88545b1c70479b46e3390683b8da75f89fe'")
s=s.replace("        assert 'DPDKRF_PRACH_LINEAR_AMP' in strings", "        assert 'DPDKRF_PRACH_LINEAR_AMP' in strings\n        assert 'FO_PHASE_CONTINUOUS_INIT mode=1 chunk=128' in strings")
s=s.replace("        protected(inv);idle()\n        state.update", "        state['link_overrides']={str(stage/'nr-ue.c.o'):sha(stage/'nr-ue.c.o'),str(stage/'libPHY_NR_UE.a'):sha(stage/'libPHY_NR_UE.a'),str(archive):sha(archive)}\n        state['active_prach_logic_preserved']=True\n        protected(inv);idle()\n        state.update")
write('build_isolated.py',s)
t=(BASE/'run_build_authorized.py').read_text(encoding='utf-8')
t=t.replace('prach_linear_amp_assets_','fo_continuous_assets_').replace('ue-prach-linear-amp-','ue-fo-continuous-')
t=t.replace('nr_prach.c','nr_phy_common.c').replace('oai_prach_linear_amp.h','oai_fo_phase_continuous.h').replace('prach-linear-amp.patch','fo-phase-continuous.patch')
t=t.replace("'fo-phase-continuous.patch']", "'fo-phase-continuous.patch','phy-final-manifest.json','phy-review-report.json','real-iq-comparison.json']")
write('run_build_authorized.py',t)
print(json.dumps({'prepared_local_only':True,'assets':assets,'active_main':'465b0321','three_overrides':['nr-ue.c.o','libPHY_NR_UE.a','libnr_phy_common.a']},indent=2))
