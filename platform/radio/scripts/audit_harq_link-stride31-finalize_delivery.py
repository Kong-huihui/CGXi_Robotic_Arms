"""Freeze this maintenance's exact local changes and remote proof, not RF state."""
import difflib,hashlib,json
from pathlib import Path
here=Path(__file__).resolve().parent;root=here.parents[1]
diff=[]
for name in ('radio_session.py','platform_control.py'):
    after=(root/name).read_text();before=after
    for line in after.splitlines(keepends=True):
        if ('p.add_argument(\'--harq-link-stride\'' in line or line.startswith('if a.harq_link_stride!=128:')
            or line.startswith("if a.harq_link_diag and a.harq_link_stride!=128:")
            or line.startswith('   if a.harq_link_diag and a.harq_link_stride!=128:')
            or line=='  harq_stride_verified=not a.harq_link_diag\n'):
            assert before.count(line)==1;before=before.replace(line,'',1)
    if name=='radio_session.py':
        begin=before.index('   if not harq_stride_verified:\n');end=before.index("   if a.role=='ue'",begin)
    else:
        begin=before.index('    if a.harq_link_diag:\n');end=before.index("    print('PDU_SESSION_READY'",begin)
    before=before[:begin]+before[end:]
    (here/(name+'.before')).write_text(before)
    diff.extend(difflib.unified_diff(before.splitlines(True),after.splitlines(True),'a/'+name,'b/'+name))
helper=(root/'verify_harq_stride.py').read_text()
diff.extend(difflib.unified_diff([],helper.splitlines(True),'/dev/null','b/verify_harq_stride.py'))
(here/'launcher-changes.diff').write_text(''.join(diff))
files=['radio_session.py','platform_control.py','verify_harq_stride.py','audit_harq_link/stride31/nr_harq_link_diag.h','audit_harq_link/stride31/harq-stride31-header.patch','audit_harq_link/summarize_trace.py']
report={'status':'Both hosts fully built; default diagnostics OFF and stride128; RF not started. Local launchers/helper ready for parent upload.',
        'files':{name:hashlib.sha256((root/name).read_bytes()).hexdigest()for name in files},'hosts':{},
        'validation':json.loads((here/'launcher-test-result.json').read_text()),
        'upload_required':['radio_session.py','platform_control.py (local controller)','verify_harq_stride.py'],
        'compatibility':'31 requires diagnostics and rejects old pipeline5; absent flag preserves existing128 launch command. Both role constructors are verified by each supervisor; controller additionally verifies both logs before PDU ready. Old variant128 uses explicit legacy status interpretation only.',
        'first_attempt':'Both builds succeeded but exe was accidentally classified as unchanged mapped dependency. Both safely rolled back full target+binary. Retry explicitly excludes only main exe and preserves every real mapped library.'}
for role in ('gnb','ue'):
    state=json.loads((here/('deployment-'+role+'.json')).read_text())['result']
    assert state['phase']=='complete_default128_off'
    report['hosts'][role]={k:state[k] for k in ('backup','phase','header_after','changed_outputs','build_settings','builds')}
    report['hosts'][role]['executable']={name:item for name,item in state['after_outputs'].items()if name in state['changed_outputs']}
    report['hosts'][role]['runtime_dependencies_unchanged']=state['mapped_dependencies_before']==state['mapped_dependencies_after']
(here/'completion-summary.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
