"""Local upload-plan inspection; never invokes backup, SSH, git or commit."""
import ast
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))

def main():
    root='/home/yuzhuo/fix_oran/hardware_migration_20261113'
    uploads=[]
    def put_lf(_sftp,source,destination):
        uploads.append((str(Path(source)).replace('\\','/'),destination))
    script=ROOT/'backup_current_checkpoint.py'
    tree=ast.parse(script.read_text(encoding='utf-8'))
    namespace={'Path':Path,'root':root,'ueroot':'/home/kong/fix_oran/hardware_migration_20261113',
               'sftps':{'gnb':None,'ue':None},'put_lf':put_lf}
    body=next(n for n in tree.body if isinstance(n,ast.Try)).body
    safe_count=0
    for statement in body:
        calls=[x for x in ast.walk(statement) if isinstance(x,ast.Call)]
        if not any(isinstance(x.func,ast.Name) and x.func.id=='put_lf' for x in calls):continue
        if any(isinstance(x.func,ast.Attribute) and x.func.attr in ('exec_command','open','read','recv_exit_status') for x in calls):continue
        if not isinstance(statement,(ast.For,ast.Expr)):continue
        if isinstance(statement,ast.Expr) and not isinstance(statement.value,ast.Call):continue
        # These selected branches contain only local Path iteration/filtering and
        # calls to our inert sink. Reject unexpected newly introduced I/O names.
        names={x.func.id for x in calls if isinstance(x.func,ast.Name)}
        assert names <= {'put_lf','Path','str','any'},names
        exec(compile(ast.Module(body=[statement],type_ignores=[]),'<local-upload-plan>','exec'),namespace)
        safe_count+=1
    uploads.append(('checkpoint_progress.py',root+'/scripts/checkpoint_progress.py'))
    for file in (ROOT/'evidence').glob('*.json'):
        uploads.append((file.relative_to(ROOT).as_posix(),root+'/evidence/'+file.name))
    for directory in (ROOT/'evidence').iterdir():
        if directory.is_dir():
            for file in directory.glob('*.json'):
                uploads.append((file.relative_to(ROOT).as_posix(),root+'/evidence/'+directory.name+'-'+file.name))
    mapping={src:dst for src,dst in uploads}
    required=['verify_gnb_rx_burst.py','continuity_launch.py','continuity_monitor.py',
              'run_controlled_case.py','run_link_trial.py','run_communication_profile.py',
              'recovery_probe.py','radio_session.py','platform_control.py','measure_throughput.py',
              'audit_validity_20261114/analyze_service_window.py',
              'audit_validity_20261114/PAPER_CONFIGURATION_AUDIT.md',
              'audit_validity_20261114/paired-measurement-independent-review-20261116.json',
              'audit_validity_20261114/resync_phy_state/audit.json',
              'audit_validity_20261114/resync_phy_state/reset-residual-integrator.patch',
              'audit_resync_20261114/timing/paired_measurement/test_paired_controller.py',
              'audit_resync_20261114/timing/paired_measurement/test_pair_wrappers.py',
              'ue_fo_phase_continuous.py','commit_checkpoint_checked.py','review_checkpoint_scan.py']
    required_status={x:{'exists':(ROOT/x).is_file(),'included':x in mapping,
                        'destination':mapping.get(x),
                        'sha256':hashlib.sha256((ROOT/x).read_bytes()).hexdigest() if (ROOT/x).is_file() else None}
                     for x in required}
    # Exercise the exact existing scanner loop on a bounded set of new authored
    # code, importing only the read-only local credential parser. Do not expose
    # credential values or matched source text in the report.
    import remote_ops
    secrets=remote_ops.credentials()
    scan_tree=ast.parse((ROOT/'commit_checkpoint_checked.py').read_text(encoding='utf-8'))
    scanner=next(n for n in ast.walk(scan_tree) if isinstance(n,ast.For)
                 and isinstance(n.target,ast.Tuple) and [getattr(t,'id',None) for t in n.target.elts]==['no','line'])
    compiled=compile(ast.Module(body=[scanner],type_ignores=[]),'<exact-local-scanner-loop>','exec')
    scan_paths=set(required)
    for directory in ['audit_resync_20261114/timing/paired_measurement',
                      'audit_resync_20261114/timing/rx_burst',
                      'audit_validity_20261114/resync_phy_state']:
        scan_paths.update(p.relative_to(ROOT).as_posix() for p in (ROOT/directory).rglob('*')
                          if p.is_file() and p.suffix in ('.json','.py','.patch','.h','.md'))
    hits=[];examined=0
    for name in sorted(scan_paths):
        file=ROOT/name
        if not file.is_file():continue
        lines=file.read_text(encoding='utf-8').splitlines()
        env={'re':re,'credentials':lambda:secrets,'hits':[],
             'diff':'\n'.join('+'+line for line in lines)}
        exec(compiled,env)
        examined+=1
        for number in sorted(set(env['hits'])):
            text=lines[number-1]
            try:
                parsed=ast.parse(text)
                is_import=len(parsed.body)==1 and isinstance(parsed.body[0],(ast.Import,ast.ImportFrom))
            except (SyntaxError,IndentationError):is_import=False
            digest_pattern = name=='commit_checkpoint_checked.py' and 'reviewed_source_digest=' in text
            hits.append({'file':name,'source_line':number,
                         'classification':'Python import statement false positive' if is_import else ('Scanner digest-allowlist pattern literal false positive' if digest_pattern else 'Manual redacted review needed'),
                         'included':name in mapping})
    collisions={destination:sorted({source for source,d in uploads if d==destination})
                for destination in {d for _,d in uploads}}
    collisions={d:s for d,s in collisions.items() if len(s)>1}
    report={'scope':'Local-only AST replay of inert upload sink and exact credential-scanner loop; no SSH/backup/git/staging/commit',
       'backup_sha256':hashlib.sha256(script.read_bytes()).hexdigest(),
       'commit_helper_sha256':hashlib.sha256((ROOT/'commit_checkpoint_checked.py').read_bytes()).hexdigest(),
       'local_plan_branches_evaluated':safe_count,'planned_local_files':len(mapping),
       'required_coverage':required_status,'flattened_destination_collisions':collisions,
       'scanner_probe':{'files_checked':examined,'matches':hits,
         'not_actual_staged_diff':True,
         'limitation':'Treats complete bounded selected files as additions; old already-staged/committed lines may not appear in the real diff. Scanner checks configured SSH password values only; it is not a general NAS/SIM/API credential detector.'},
       'notes':['verify_gnb_rx_burst is explicit; analyze_service_window is included by recursive audit_validity rule under a flattened scripts basename. Paired launcher files are explicit and nested fixtures/reports are recursively included.',
         'Cached official PDFs and private_snapshots are excluded; doc stores only source path/hash and official URL.',
         'Recursive backup skips exact path segments source/private/baseline/own_snapshot/vendor_snapshot etc. Hash metadata and authored patches remain included.',
         'Audit flattening preserves content but not original relative directory layout. Some fixture scripts using parents[3] require restoring their source tree before running from the backup.',
         'The committer stages all existing remote docs/scripts/patches/evidence, not only this upload plan. Final staged diff and secret scan must be reviewed by root after upload.',
         'Current hard-coded commit title refers only to three recoveries and the continuity permission fix. A long202 milestone should use a truthful updated title, not imply success before actual completion.',
         'Do not weaken or bypass credential checks. For verified import-only false positives, add exact reviewed source-line exceptions or reorder the import to an already reviewed form; unknown matches need redacted review.']}
    output=ROOT/'audit_validity_20261114/checkpoint-coverage-independent-review-20261116.json'
    output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'report':str(output),'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),
                      'missing':[x for x,v in required_status.items() if v['exists'] and not v['included']],
                      'scanner_matches':hits,'collisions':len(collisions)}))

if __name__=='__main__':main()
