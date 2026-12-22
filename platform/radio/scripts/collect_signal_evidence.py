from pathlib import Path
from remote_ops import run
import json,shlex
u='/home/kong/fix_oran/hardware_migration_20261113/private/iq80'
r='/home/yuzhuo/fix_oran/hardware_migration_20261113/private'
data=run('ue','sudo -n cat '+shlex.quote(u+'/signal-analysis.json'),20)
assert data.get('exit')==0,data
record=json.loads(data['stdout'])
meta=run('ue','grep -E '+shlex.quote('CAPTURE|IQ_BLOCK|exchange Falg')+' '+shlex.quote(u+'/capture.log'),20)
assert meta.get('exit')==0,meta
record['capture_log_selected_lines']=meta['stdout'].splitlines()
Path('evidence/iq80-signal-analysis.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
cal=run('gnb','grep -E '+shlex.quote('CALIBRATION_READ|CTRL_ACK')+' '+shlex.quote(r+'/cal81.log'),20)
assert cal.get('exit')==0,cal
Path('evidence/cal81-readonly.json').write_text(json.dumps({'read_only_calibration':True,'result':cal},indent=2)+'\n',encoding='utf-8')
print('Saved aggregate signal diagnostics and calibration readback; raw IQ remains private')
