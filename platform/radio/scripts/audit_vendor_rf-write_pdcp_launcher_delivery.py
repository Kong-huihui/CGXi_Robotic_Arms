from pathlib import Path
import hashlib,json,datetime
r=Path(__file__).resolve().parents[1]
files=['platform_control.py','radio_session.py','pdcp_reordering_config.py']
report={'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
 'files':{f:hashlib.sha256((r/f).read_bytes()).hexdigest() for f in files},
 'scope':'Local only. Only PDCP-specific edits to the two launchers; helper unchanged. No remote deployment, configuration change or RF.',
 'cli':'--pdcp-reordering-ms 100|200 on platform_control start; forwarded to both roles.',
 'default':'None does not add config, UE arguments, manifest keys, imports, or verification calls. Existing max-MCS, HARQ stride and other paths preserved.',
 'behavior':'gNB top-level registered pdcp.drb.t_reordering string. UE both explicit 100/200 use ASN1_debug1. Before PDU_SESSION_READY, gNB live configuration hash/timer and UE actual received DRB1 RadioBearerConfig timer must match.',
 'binding':'Both roles bind case, manifest role/timer, helper SHA, radio PID and start ticks, cwd, executable SHA, full actual argv, log path/dev/inode and stdout/stderr FD identity. gNB also binds actual -O path/config hash. No stale other-case log accepted.',
 'failure':'Received mismatch/malformed/identity failure refuses ready and invokes existing paired-stop path. Missing/incomplete received XML waits within existing attach timeout. Sanitized pdcp-verification.json saved in each case; full XML remains radio.log under private.',
 'tests':{'py_compile':'passed','test_pdcp_reordering_config.py':'12 groups passed','test_pdcp_launcher_integration.py':'8 groups passed; 12 process/log identity corruptions plus config mismatch, timer mismatch/missing/incomplete, defaults and both-role forwarding'},
 'deployment':'Upload radio_session.py and unchanged pdcp_reordering_config.py to BOTH roots/scripts. platform_control.py is local. Do not enable flag until helper uploaded to both. Run explicit100 first to validate real UE XML formatting at same ASN1 log level as200.',
 'limitation':'Received XML fixture remains source-derived; actual100 run is required to validate stdout formatting/interleaving. No claim of live PDCP performance yet.'}
(r/'audit_vendor_rf/pdcp_launcher_delivery.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'files':report['files'],'tests':report['tests']}))
