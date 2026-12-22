"""Stream the helper's default inspect over SSH. Does not upload or create files."""
import base64,json
import fetch_sources as fetch
names=['build-rollback-preview.json','ninja-readonly-plan.json','candidate/executables/nr-ue.c']
assets={n:base64.b64encode((fetch.OUT/n).read_bytes()).decode() for n in names}
code=(fetch.OUT/'stage_resync_candidate.py').read_text()
remote_path=fetch.ROOTS['ue']+'/../control/resync-review/stage_resync_candidate.py'
wrapper='__file__='+repr(remote_path)+'\nINLINE_ASSETS='+repr(assets)+'\n'+code
c=fetch.remote_ops.connect('ue')
try:
 stdin,stdout,stderr=c.exec_command('sudo -n python3 -B -',timeout=120)
 stdin.write(wrapper);stdin.flush();stdin.channel.shutdown_write()
 raw=stdout.read();err=stderr.read().decode(errors='replace');rc=stdout.channel.recv_exit_status()
 if rc:
  print(err);raise RuntimeError('readonly_inspect_failed')
 result=json.loads(raw)
 (fetch.OUT/'guarded-inspect-result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
 print(json.dumps({'status':result['status'],'protected_count':len(result['protected']),
  'source_count':len(result['source_hashes']),'RF_started':result['RF_started'],'production_changes':result['production_changes']}))
finally:c.close()
