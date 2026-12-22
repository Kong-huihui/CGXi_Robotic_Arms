"""Execute the explicitly authorized RF-off baseline scratch probe, bounded110s."""
from pathlib import Path
import json,shlex
from deploy_resync_authorized import BASE,remote_ops,remote_json
c=remote_ops.connect('ue')
try:
 script=(BASE/'rebuild_baseline_probe_remote.py').read_text(encoding='utf-8')
 result=remote_json(c,'sudo -n timeout --kill-after=5 110 python3 -B -',script)
 (BASE/'baseline-probe-result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
 if result['exit']==0:
  state=result['result'];operation=state['operation']
  assert state['status']=='complete_not_installed' and state['production_mutated'] is False
  for name in ['result.json','original-nrue.asm','rebuilt-nrue.asm']:
   _,out,err=c.exec_command('sudo -n cat '+shlex.quote(operation+'/'+name),timeout=30)
   raw=out.read();assert out.channel.recv_exit_status()==0
   (BASE/('baseline-probe-'+name)).write_bytes(raw)
  print(json.dumps({'status':state['status'],'operation':operation,'object_text_identical':state['object_text_identical'],
    'function_size_differences':state['function_size_differences'],'changed_object_sections':state['changed_object_sections'],
    'original_main_unchanged':state['original_main_unchanged']},indent=2))
 else:print(json.dumps({'exit':result['exit'],'stderr':result['stderr'],'status':'probe_failed_no_install'},indent=2))
finally:c.close()
