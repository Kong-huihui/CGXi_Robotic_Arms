"""Small new glue tests only; no SSH, RF, production mutation or decoder run."""
from pathlib import Path,PurePosixPath
from types import SimpleNamespace
import copy,hashlib,json,os,subprocess,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
import private_llr_runtime as runtime
import build_fo_llr_isolated as builder
from build_fo_llr_isolated import parse_compile,parse_link,compile_args,link_args,SOURCE,NRUE_LINK,COMMON_LINK
from analyze_llr import aggregate

passed=[]
def yes(name,condition):
    if not condition:raise AssertionError(name)
    passed.append(name)
def rejects(name,fn):
    try:fn()
    except (ValueError,AssertionError):passed.append(name)
    else:raise AssertionError(name)

ready=runtime.READY+'\n'
yes('ready_exact',runtime.verify_log(ready)['state_verified'])
yes('ready_ansi',runtime.verify_log('\x1b[32m'+ready)['state_verified'])
for name,text in [('missing',''),('duplicate',ready*2),('failed','PRIVATE_LLR_STATUS ready=0\n'),('unflushed',ready.rstrip()),('extra',ready.rstrip()+' junk\n')]:
    yes('ready_reject_'+name,not runtime.verify_log(text)['state_verified'])
env={'OAI_PRIVATE_LLR_CAPTURE':'1','OAI_PRIVATE_LLR_DIR':'/tmp/stale','OTHER':'safe'};runtime.scrub(env)
yes('default_scrubs_inherited_capture',env=={'OTHER':'safe'})
yes('OFF_no_HARQ_zero_collector_proven',runtime.check_off_evidence({}, {}, '', False, [])['collector_absence_checked'])
yes('OFF_with_HARQ_no_false_absence_claim',not runtime.check_off_evidence({'OAI_HARQ_LINK_DIAG':'1'}, {b'OAI_HARQ_LINK_DIAG':b'1'}, '',False,None)['collector_absence_checked'])
rejects('OFF_reject_actual_capture_env',lambda:runtime.check_off_evidence({}, {b'OAI_PRIVATE_LLR_CAPTURE':b'1'}, '',False,[]))
rejects('OFF_reject_collector',lambda:runtime.check_off_evidence({}, {}, '',False,[{'tid':5}]))
rejects('OFF_reject_ready_record',lambda:runtime.check_off_evidence({}, {}, runtime.READY+'\n',False,[]))
rejects('OFF_reject_binding',lambda:runtime.check_off_evidence({}, {}, '',True,[]))
args=SimpleNamespace(ue_private_llr_capture=True,ue_prach_linear_amp=128,role='ue',driver='rebuilt',dpdk_haswell=True,
    ue_software_fo=True,cont_fo_comp=1,ue_control_reliable=True,ue_sync_iq_gain2=True,rx_shift=1,rx_after_sync_shift=None,
    rx_headroom=False,ue_ldpc_input_shift=0)
runtime.validate_cli(args);passed.append('explicit_supported_CLI')
for field,value in [('role','gnb'),('ue_reference',True),('ue_pipeline_variant','old'),('reference_reliable_v2',True),('ue_ldpc_input_shift',1),('ue_ldpc_input_shift',None),('rx_headroom',True),('rx_shift',2),('iq_diagnostics',True),('prach_capture',True),('harq_link_diag',True)]:
    bad=copy.copy(args);setattr(bad,field,value);rejects('CLI_reject_'+field+'_'+str(value),lambda:runtime.validate_cli(bad))
m={'role':'ue','command':['x'],'env':{'x':'1'},'files':{'x':'a'},'experiment_options':{'ue_private_llr_capture':True}}
digest=runtime.manifest_contract_sha(m);amended=copy.deepcopy(m);amended['mapped_libraries']={'new':'proof'};amended['harq_sampling_verified']={'verified':True}
yes('mutable_startup_proofs_not_false_identity_change',runtime.manifest_contract_sha(amended)==digest)
amended['env']['x']='2';yes('changed_actual_environment_changes_contract',runtime.manifest_contract_sha(amended)!=digest)
builder.SOURCE=PurePosixPath(str(SOURCE).replace('\\','/'))
compiler=f'/usr/bin/cc -DNR_UE_CAPABILITY_SLOT_RX_TO_TX=3 -o CMakeFiles/PHY_NR_UE.dir/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c.o -MT obj -MF dep -c {builder.SOURCE}'
args,obj=parse_compile(compiler);out=compile_args(args,PurePosixPath('/private/test.c'),PurePosixPath('/private/test.o'),PurePosixPath('/private/include'))
yes('compile_exact_TU_redirect',out[out.index('-c')+1]=='/private/test.c' and out[out.index('-o')+1]=='/private/test.o' and out[out.index('-MF')+1]=='/private/test.o.d')
rejects('compile_wrong_pipeline',lambda:parse_compile(compiler.replace('SLOT_RX_TO_TX=3','SLOT_RX_TO_TX=5')))
rejects('compile_shell_rejected',lambda:parse_compile(compiler+' && touch bad'))
link=f': && /usr/bin/c++ {NRUE_LINK} libPHY_NR_UE.a {COMMON_LINK} -o nr-uesoftmodem && :'
linked=link_args(parse_link(link),PurePosixPath('/private/stage'),PurePosixPath('/private/phy.a'),PurePosixPath('/private/main'))
yes('link_three_inputs_redirected',all(x in linked for x in ['/private/stage/nr-ue.c.o','/private/phy.a','/private/stage/libnr_phy_common.a','/private/main']))
rejects('link_missing_common',lambda:parse_link(link.replace(COMMON_LINK,'')))
stats=aggregate([-32768,-128,-1,0,1,127,128,32767])
yes('signed_statistics_no_int16_abs_overflow',stats['absolute_quantiles']['1']==32768 and stats['int16_boundary_count']==2 and stats['pre_unmatch_outside_int8_range_count']==3)
zero=aggregate([0]*8);yes('zero_population_not_positive_signal',zero['RMS']==0 and zero['negative_fraction_nonzero'] is None)

preview=HERE/'integration_20261116_v7/preview/run_link_trial.py'
env=dict(os.environ,PYTHONPATH=str(ROOT))
def wrapper(path,extra):
    proc=subprocess.run([sys.executable,str(path),'gluecheck','--dry-run',*extra],cwd=ROOT,env=env,text=True,capture_output=True,timeout=15)
    return proc
for flags in [[],['--gnb-tx-zero-cache'],['--gnb-rx-burst-limit','32'],['--software-fo','--fixed-rx-shift','1','--ue-sync-iq-gain2','--prach-linear-amp','128','--fo-phase-continuous'],['--recovery-cycles','3','--pre-recovery-tcp-seconds','60','--followup-congestion','cubic'],['--followup-congestion','bbr','--followup-congestion','cubic']]:
    original=wrapper(ROOT/'run_link_trial.py',flags);candidate=wrapper(preview,flags)
    yes('default_argv_unchanged_'+str(len(flags)),original.returncode==0 and candidate.returncode==0 and json.loads(original.stdout)==json.loads(candidate.stdout))
flags=['--software-fo','--fixed-rx-shift','1','--ue-sync-iq-gain2','--prach-linear-amp','128','--private-llr-capture','--ldpc-input-shift','0','--no-harq-trace']
result=wrapper(preview,flags);yes('capture_flag_forwarded_explicitly',result.returncode==0 and '--ue-private-llr-capture' in json.loads(result.stdout)['arguments'])
yes('capture_preserves_automatic_gnb_burst_gate','--verify-gnb-rx-burst' in json.loads(result.stdout)['arguments'])
yes('wrapper_reject_ambiguous_HARQ_collectors',wrapper(preview,[x for x in flags if x!='--no-harq-trace']).returncode!=0)
for suffix in [['--recovery-cycles','1'],['--ldpc-input-shift','1'],['--gnb-reference'],['--followup-congestion','cubic'],['--pre-recovery-tcp-seconds','20','--recovery-cycles','1']]:yes('wrapper_reject_'+suffix[0],wrapper(preview,flags+suffix).returncode!=0)
manifest=json.loads((HERE/'integration_20261116_v7/patch-manifest.json').read_text())

original_controller=(ROOT/'run_controlled_case.py').read_text()
candidate_controller=(preview.parent/'run_controlled_case.py').read_text()
begin="  if '--verify-gnb-rx-burst' in a.radio_options and '--rx-burst-limit' in a.radio_options:\n"
end="  if continuity_cases:\n"
burst_block=original_controller.split(begin,1)[1].split(end,1)[0]
yes('post_stop_burst_proof_exactly_preserved',begin+burst_block in candidate_controller)
yes('burst_proof_precedes_LLR_postflight',candidate_controller.index(begin)<candidate_controller.index("  if '--ue-private-llr-capture' in a.radio_options:"))
yes('burst_checks_all_recovered_cases_preserved','for radio_case in [a.name,*extra_gnb_cases]:' in burst_block and "proof.get('same_generation_stopped') is True" in burst_block)
original_platform=(ROOT/'platform_control.py').read_text()
candidate_platform=(preview.parent/'platform_control.py').read_text()
pending=original_platform.split('    if a.verify_gnb_rx_burst:\n',1)[1].split("    print('PDU_SESSION_READY'",1)[0]
yes('live_pending_final_burst_condition_exactly_preserved','    if a.verify_gnb_rx_burst:\n'+pending in candidate_platform)
yes('root_launcher_files_unchanged',all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==row['source_sha256'] for name,row in manifest['files'].items()))
report={'passed':len(passed),'cases':passed,'RF':False,'SSH':False,'decoder_executed':False,'production_modified':False,
 'scope':'New CLI/dry-run/log/statistics/compile-link-transform guards only. Real production apply/build and runtime collector gate remain future RF-off checks.'}
(HERE/'integration-glue-tests.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
