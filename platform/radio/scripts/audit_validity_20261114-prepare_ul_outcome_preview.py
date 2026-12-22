"""Three-launcher, default-OFF UL diagnostic preview; never writes root files."""
from pathlib import Path
import difflib,hashlib,json
ROOT=Path(__file__).resolve().parents[1];OUT=Path(__file__).with_name('ul_outcome_preview')
def replace(t,o,n):
    assert t.count(o)==1,o
    return t.replace(o,n,1)
def transform(name,t):
    line=next(x for x in t.splitlines(True) if x.startswith("p.add_argument('--ul-lower-band-only',"))
    t=replace(t,line,line+"p.add_argument('--gnb-ul-outcome-diag',action='store_true',help='Registered default-OFF bounded UL CRC/allocation counters; export only at exit')\n")
    if name=='radio_session.py':
        anchor="if a.ul_lower_band_only:\n"
        t=replace(t,anchor,"if a.gnb_ul_outcome_diag:\n assert a.role=='gnb' and a.gnb_rlc_poll_stage and not a.gnb_reference and not a.ue_reference and not a.reference_current_io\n assert a.driver=='rebuilt' and a.dpdk_haswell and values(a.rf_plan)['prbs']==273\n"+anchor)
        anchor="env.pop('OAI_FO_PHASE_CONTINUOUS',None)\n"
        t=replace(t,anchor,anchor+"env.pop('OAI_UL_OUTCOME_DIAG',None)\n")
        anchor="if a.gnb_rlc_poll_highest: env['OAI_RLC_POLL_HIGHEST_SN']='1'\n"
        t=replace(t,anchor,anchor+"if a.gnb_ul_outcome_diag: env['OAI_UL_OUTCOME_DIAG']='1'\n")
        t=replace(t,"or k in ('LD_LIBRARY_PATH','OAI_FO_PHASE_CONTINUOUS')","or k in ('LD_LIBRARY_PATH','OAI_FO_PHASE_CONTINUOUS','OAI_UL_OUTCOME_DIAG')")
        anchor="bind_ul_lower_band_only(manifest,config,a.ul_lower_band_only,a.rf_plan)\n"
        t=replace(t,anchor,anchor+"if a.gnb_ul_outcome_diag:\n from gnb_ul_outcome_diag import launch_binding as ul_outcome_binding\n manifest['experiment_options']['gnb_ul_outcome_diag']=True\n manifest['gnb_ul_outcome_diag']=ul_outcome_binding(root,work,manifest)\n")
    elif name=='platform_control.py':
        anchor="if a.ul_lower_band_only:\n"
        t=replace(t,anchor,"if a.gnb_ul_outcome_diag:\n assert a.gnb_rlc_poll_stage and not a.gnb_reference and not a.ue_reference and not a.reference_current_io\n assert a.driver=='rebuilt' and a.dpdk_haswell and values(a.rf_plan)['prbs']==273\n"+anchor)
        anchor="   if role=='gnb' and a.ul_lower_band_only: command=command.replace(' > ',' --ul-lower-band-only > ',1)\n"
        t=replace(t,anchor,anchor+"   if role=='gnb' and a.gnb_ul_outcome_diag: command=command.replace(' > ',' --gnb-ul-outcome-diag > ',1)\n")
        anchor="    print('PDU_SESSION_READY',addr.strip(),flush=True)\n"
        t=replace(t,anchor,"    if a.gnb_ul_outcome_diag:\n     observed=json.loads(call('gnb',f'sudo -n python3 {ROOTS[\"gnb\"]}/scripts/gnb_ul_outcome_diag.py {a.name}',15))\n     assert observed.get('state_verified') is True,observed\n     print('GNB_UL_OUTCOME_OBSERVATION_INITIALIZED',flush=True)\n"+anchor)
    else:
        anchor="if a.ul_lower_band_only: assert not a.gnb_reference and not a.reference_reliable_v2 and values(a.rf_plan)['prbs']==273\n"
        t=replace(t,anchor,anchor+"if a.gnb_ul_outcome_diag: assert a.rlc_poll_stage and not a.gnb_reference and not a.reference_reliable_v2 and values(a.rf_plan)['prbs']==273\n")
        anchor="if a.ul_lower_band_only:args+=['--ul-lower-band-only']\n"
        t=replace(t,anchor,anchor+"if a.gnb_ul_outcome_diag:args+=['--gnb-ul-outcome-diag']\n")
    return t
def main():
    OUT.mkdir(exist_ok=True);patch=[];r={'scope':'Local preview only; runtime helper separately sealed to timing build receipt. No automatic shutdown proof or cleanup dependency.','files':{}}
    for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
        old=(ROOT/name).read_text(encoding='utf8');new=transform(name,old);compile(new,name,'exec');(OUT/name).write_text(new,encoding='utf8',newline='\n')
        patch.extend(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/'+name,tofile='b/'+name))
        r['files'][name]={'before_sha256':hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'preview_sha256':hashlib.sha256((OUT/name).read_bytes()).hexdigest()}
    pp=OUT/'ul-outcome-launcher.patch';pp.write_text(''.join(patch),encoding='utf8',newline='\n');r['patch_sha256']=hashlib.sha256(pp.read_bytes()).hexdigest()
    helper=Path(__file__).with_name('gnb_ul_outcome_diag.py');r['helper_sha256']=hashlib.sha256(helper.read_bytes()).hexdigest()
    r['build_receipt']='audit_resync_20261114/timing/ul_outcome/built-manifest.json';r['build_receipt_sha256']=hashlib.sha256((ROOT/r['build_receipt']).read_bytes()).hexdigest()
    (OUT/'delivery.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf8');print(json.dumps(r,indent=2))
if __name__=='__main__':main()
