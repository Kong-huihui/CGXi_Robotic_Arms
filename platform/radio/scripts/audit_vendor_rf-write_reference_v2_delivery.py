from pathlib import Path
import hashlib,json,re,datetime
r=Path(__file__).resolve().parents[1];a=r/'audit_vendor_rf';d=a/'reference_v2_delivery'
deployed=json.loads((d/'deployment-result.json').read_text(encoding='utf-8'))
build=json.loads((d/'gnb-build-result.json').read_text(encoding='utf-8'))
patches=json.loads((a/'reference_v2_launcher_preview/patch-manifest.json').read_text(encoding='utf-8'))
source=(r/'private_snapshots/recent/refue122/ue/radio.log').read_text(encoding='utf-8',errors='replace')
names=[{'line':i,'text':line}for i,line in enumerate(source.splitlines(),1)if re.search(r'threadCreate\(\) for (Tpool\d+_\d+|DL__actor|UL__actor):',line)]
files=['audit_vendor_rf/reference_v2_delivery/reference_reliable_v2.py','audit_vendor_rf/patch_reference_v2_launchers.py','audit_vendor_rf/deploy_reference_reliable_v2_isolated.py','audit_vendor_rf/test_reference_reliable_v2.py']
report={'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'status':'Built/copied/registered isolated UE v2; no launcher installed; no RF run',
 'deployed':deployed,'build_output':build['output'],'abi_values':build['abi_values'],
 'protected_reference_unchanged':build['protected_reference_hashes_unchanged'],'current_own_new_ldpc_and_other_ue_protected_unchanged':True,
 'adapter_source_unchanged':build['source_inputs_unchanged'],'compile_adjustment':'Initial reference-header compile lacked RTLD_DEFAULT because _GNU_SOURCE appeared after system includes. Retry only added -D_GNU_SOURCE to isolated compile flags; identical adapter source and ABI. First failure logs retained; successful build uses v2/gnu-build.',
 'files_sha256':{x:hashlib.sha256((r/x).read_bytes()).hexdigest()for x in files},
 'launcher_preview':'audit_vendor_rf/reference_v2_launcher_preview','patches':patches,
 'tests':'14 offline groups passed: trusted ABI mismatch, unsealed/missing registration, protected hashes, maps/transport origin, PID generation, actor/workers, LLR0/1 rejection, idempotent patch syntax, six baseline/legacy-reference preparation cases byte-identical, ordinary platform remote command sequence byte-identical. All preview files and sealed guard py_compile passed. Actual cold verify_package passed on UE against134DPDK hashes.',
 'prior_reference_runtime_thread_names':names,
 'deployment_steps':[
  'Review five .patch files and beforeSHA in patch-manifest. If root source changed, rerun patch_reference_v2_launchers.py --output to regenerate; it never overwrites working scripts.',
  'Use ONLY sealed reference_v2_delivery/reference_reliable_v2.py (registration SHA pinned); the audit_vendor_rf template remains UNBUILT and intentionally refuses launch.',
  'Put sealed guard beside local platform_control.py and in UE scripts. Put patched radio_session.py on both hosts if using one common script; guard only required on UE unless an own-only path invokes no v2 import. Update UE verify_ue_control.py, owned_thread_tuning.py, owned_thread_snapshot.py from reviewed previews.',
  'Select --ue-reference --reference-reliable-v2 --ue-control-reliable --driver rebuilt --dpdk-haswell --ue-worker-profile e6 --ue-wide-cpus --burst-tx. Keep current RX/postRX, gNBsettings, pairedlayout andTCP as chosen baseline.',
  'Omit --reference-current-io (that names v1), both --harq-link-diag and nondefault --harq-link-stride, all explicit --ue-ldpc-input-shift (including0), pipelinevariant and PDCP100/200 experiment. Run an owned trace-off control for comparison.',
  'At runtime launcher waits12s then verifies registered actual maps and all6 exact workers/6actors; platform waits for that, rechecks, then existing startup/frequency hardware-state gate must pass before PDU_SESSION_READY. uerxnormal tuning/snapshot accept only the registered v2 identity.'
 ],
 'rollback':'Select own stack and leave new v2 directories unused. No lower/PHY/source restoration required because none were changed.',
 'not_claimed':'No v2 RF throughput, real frequency-state barrier or live e6 worker result yet. These are mandatory launch gates for the upcoming controlled trial.',
 'ssh_state':'All maintenance SSH connections closed; exclusive UE window explicitly released to root.'}
(a/'reference_v2_complete_delivery.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'status':report['status'],'files_sha256':report['files_sha256'],'protected_reference_unchanged':report['protected_reference_unchanged']}))
