"""Install reviewed controller helpers only while both radios are idle."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shlex
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect

COMMON=['rf_channel_plan.py','continuity_monitor.py','radio_session.py','prach_capture.py','ul_mcs_table_guard.py','nr_tdd_profile.py','ul_waveform_profile.py']
UE=['private_llr_runtime.py','ue_fo_phase_continuous.py','ue_software_fo.py','verify_ue_control.py','ue_sync_iq_gain.py','ue_prach_linear_amp.py','ue_tx_observer.py','audit_validity_20261114/ue_security_observation.py']
GNB=['verify_gnb_rx_burst.py','gnb_ul_outcome_diag.py','ul_prb_profile.py','pdcch_candidate_profile.py']
IDLE=r'''
from pathlib import Path
for p in Path('/proc').glob('[0-9]*'):
 try:
  assert (p/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem'),'Radio is active'
  args=(p/'cmdline').read_bytes().split(b'\0')
  assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in args if x),'Supervisor is active'
 except (FileNotFoundError,ProcessLookupError):pass
print('IDLE')
'''
INSTALL=r'''
from pathlib import Path
import hashlib,json,os,shutil,sys,time
root=Path(ROOT_VALUE);stage=Path(STAGE_VALUE);plan=json.loads((stage/'plan.json').read_text())
assert stage.parent==root/'control' and stage.name.startswith('rf-plan-20261114-')
before=stage/'before';before.mkdir(exist_ok=False)
records={}
for name,item in plan.items():
 assert Path(name).name==name and name.endswith('.py')
 src=stage/name;dst=root/'scripts'/name
 assert src.resolve()==src and dst.resolve()==dst and not dst.is_symlink()
 data=src.read_bytes();assert hashlib.sha256(data).hexdigest()==item['sha256'];compile(data,str(dst),'exec')
 if dst.exists():
  st=dst.stat();shutil.copy2(dst,before/name)
  records[name]={'existed':True,'sha256':hashlib.sha256(dst.read_bytes()).hexdigest(),
                 'mode':st.st_mode&0o777,'uid':st.st_uid,'gid':st.st_gid,'atime_ns':st.st_atime_ns,'mtime_ns':st.st_mtime_ns}
 else:records[name]={'existed':False,'mode':0o644,'uid':src.stat().st_uid,'gid':src.stat().st_gid}
(stage/'before.json').write_text(json.dumps(records,indent=2)+'\n')
changed=[]
try:
 for name in plan:
  if records[name].get('sha256')==plan[name]['sha256']:continue
  dst=root/'scripts'/name;tmp=dst.with_name(name+'.rfplan-new');assert not tmp.exists()
  shutil.copyfile(stage/name,tmp);os.chown(tmp,records[name]['uid'],records[name]['gid']);os.chmod(tmp,records[name]['mode'])
  os.replace(tmp,dst);changed.append(name)
 sys.path.insert(0,str(root/'scripts'))
 from rf_channel_plan import values,configure_gnb,NAMES
 if root.name!='hardware_migration_20261113':raise AssertionError('Wrong root')
 if 'yuzhuo' in root.parts:
  for security in ('nea0','nea2'):
   for name in NAMES:configure_gnb((root/'configs'/('gnb-273-'+security+'.conf')).read_text(),name)
 result={'status':'installed_rf_off','root':str(root),'backup':str(stage),'installed':plan,'before':records,'channel_plan':values(),'unix':time.time()}
 (stage/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
except BaseException:
 for name in reversed(changed):
  dst=root/'scripts'/name;old=records[name]
  assert hashlib.sha256(dst.read_bytes()).hexdigest()==plan[name]['sha256'],'Refuse foreign helper change'
  if old['existed']:
   shutil.copyfile(before/name,dst);os.chown(dst,old['uid'],old['gid']);os.chmod(dst,old['mode']);os.utime(dst,ns=(old['atime_ns'],old['mtime_ns']))
  else:dst.unlink()
 raise
'''


def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args()
    clients={role:connect(role) for role in ('gnb','ue')}
    receipt={'rf_started':False,'roles':{}}
    def command(role,cmd):
        _,out,err=clients[role].exec_command(cmd,timeout=35)
        value=out.read().decode();error=err.read().decode();assert out.channel.recv_exit_status()==0,error
        return value
    try:
        for role in clients:assert command(role,'sudo -n python3 -c '+shlex.quote(IDLE)).strip()=='IDLE'
        for role in clients:
            user='yuzhuo' if role=='gnb' else 'kong';root='/home/'+user+'/fix_oran/hardware_migration_20261113'
            files=COMMON+(UE if role=='ue' else GNB)
            plan={Path(f).name:{'source':f,'sha256':hashlib.sha256(Path(f).read_bytes()).hexdigest()} for f in files}
            receipt['roles'][role]={'plan':plan,'status':'inspected_rf_off'}
            if not a.execute:continue
            stage=root+'/control/rf-plan-20261114-'+str(time.time_ns())
            command(role,'sudo -n mkdir '+shlex.quote(stage)+' && sudo -n chown '+user+':'+user+' '+shlex.quote(stage))
            sftp=clients[role].open_sftp()
            for file in files:sftp.put(file,stage+'/'+Path(file).name)
            sftp.putfo(io.BytesIO(json.dumps(plan).encode()),stage+'/plan.json');sftp.close()
            assert command(role,'sudo -n python3 -c '+shlex.quote(IDLE)).strip()=='IDLE'
            code=INSTALL.replace('ROOT_VALUE',repr(root)).replace('STAGE_VALUE',repr(stage))
            receipt['roles'][role]=json.loads(command(role,'sudo -n python3 -B -c '+shlex.quote(code)))
        receipt['status']='installed_both_rf_off' if a.execute else 'inspected_both_rf_off'
    finally:
        for client in clients.values():client.close()
        Path('audit_validity_20261114/rfplan-helper-deployment.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'status':receipt['status'],'roles':{k:v['status'] for k,v in receipt['roles'].items()}}))


if __name__=='__main__':main()
