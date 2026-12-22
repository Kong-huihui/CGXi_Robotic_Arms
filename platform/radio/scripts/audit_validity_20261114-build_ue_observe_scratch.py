"""Scratch compile and no-EAL --self-test only; no observation automatically."""
import argparse,base64,json,shlex,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).parent))
from remote_ops import run
from build_iq_capture_scratch import SCRIPT
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args()
 if not a.execute:print('Plan: standalone GET observer compile/selftest; no EAL or controls');raise SystemExit()
 src=(Path(__file__).parent/'ue_rf_state_observe.c').read_bytes()
 script=SCRIPT.replace('iq-capture-current-v1','ue-state-observe-v1').replace('ue_iq_capture_current','ue_rf_state_observe')
 script=script.replace('ASSETS',repr({'ue_rf_state_observe.c':base64.b64encode(src).decode()}))
 r=run('ue','sudo -n python3 -c '+shlex.quote(script),90)
 if r.get('exit')!=0:print(r);raise SystemExit(1)
 d=json.loads(r['stdout']);(Path(__file__).parent/'ue-state-observe-scratch-build.json').write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({k:d[k] for k in ('stage','executable','executable_sha256','selftest','protected_unchanged','EAL_started','RF_started','control_sent')}))
