"""Read-only inventory/source receipt; refuses own source fetch if RF is active."""
from pathlib import Path
import base64,hashlib,json,sys,time
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import remote_ops
ROOTS={'gnb':'/home/yuzhuo/fix_oran/hardware_migration_20261113/ran',
       'ue':'/home/kong/fix_oran/hardware_migration_20261113/ran',
       'vendor_ue':'/home/oi/lfq/oi-wireless-ran'}

CODE=r'''
from pathlib import Path
import base64,hashlib,json,os,pwd,re,subprocess,time
root=Path(ROOTPATH)
radios=[];supervisors=[]
for p in Path('/proc').iterdir():
 if not p.name.isdecimal():continue
 try:
  comm=(p/'comm').read_text().strip()
  if not (comm.startswith('nr-') or comm.startswith('python')):continue
  args=(p/'cmdline').read_bytes().split(b'\0')
  isradio=comm in ['nr-softmodem','nr-uesoftmodem']
  issuper=any(Path(a.decode(errors='replace')).name=='radio_session.py' for a in args if a)
  if not (isradio or issuper):continue
  entry={'pid':int(p.name),'comm':comm,'user':pwd.getpwuid(p.stat().st_uid).pw_name,
         'exe':os.readlink(p/'exe'),'cwd':os.readlink(p/'cwd')}
  (radios if isradio else supervisors).append(entry)
 except FileNotFoundError:pass
def git(*a):
 p=subprocess.run(['git','-c','safe.directory='+str(root),'-C',str(root),*a],capture_output=True,text=True,timeout=15)
 if p.returncode:raise RuntimeError('git_read_failed')
 return p.stdout.strip()
report={'role':ROLE,'unix':time.time(),'root':str(root),'all_radio_processes':radios,'radio_supervisors':supervisors,
        'git_head':git('rev-parse','HEAD'),'git_status':git('status','--porcelain'),'files':{},'missing':[]}
exe=root/'build-dpdkrf'/('nr-softmodem' if ROLE=='gnb' else 'nr-uesoftmodem')
if exe.is_file():report['main_sha256']=hashlib.sha256(exe.read_bytes()).hexdigest()
if ROLE in ['gnb','ue'] and (radios or supervisors):
 report['fetch_blocked']='RF_or_supervisor_present'
elif FETCH:
 names=['executables/nr-ue.c','openair2/LAYER2/NR_MAC_UE/config_ue.c','openair2/LAYER2/NR_MAC_UE/ue_init.c',
        'openair2/LAYER2/NR_MAC_UE/mac_defs.h','openair1/PHY/defs_nr_UE.h','openair1/SCHED_NR_UE/fapi_nr_ue_l1.c',
        'openair2/NR_UE_PHY_INTERFACE/NR_IF_Module.c']
 # RRC/reset call-chain sources only, never configs or credentials.
 pattern=re.compile(r'T310|rrc_go_to_idle|GO_TO_IDLE|NR_MAC_RESET|synch_request|nr_rrc_mac_config_req|reset_mac_inst|reset_nr_ue_mac|NR_UE_SYNC')
 for sub in ['openair2/RRC/NR_UE','openair2/LAYER2/NR_MAC_UE','openair2/NR_UE_PHY_INTERFACE','openair1/SCHED_NR_UE']:
  for path in (root/sub).glob('*.c'):
   if pattern.search(path.read_text(errors='replace')):names.append(str(path.relative_to(root)))
 total=0
 for name in sorted(set(names)):
  path=root/name
  if not path.is_file():report['missing'].append(name);continue
  assert path.resolve().is_relative_to(root.resolve())
  raw=path.read_bytes();total+=len(raw)
  assert total<12*1024*1024 and len(raw)<2000000
  report['files'][name]={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),
     'mode':path.stat().st_mode&0o777,'mtime_ns':path.stat().st_mtime_ns,'data':base64.b64encode(raw).decode()}
print(json.dumps(report),flush=True)
'''

def read(role,fetch):
 client=remote_ops.connect(role)
 try:
  stdin,stdout,stderr=client.exec_command('sudo -n python3 -B -' if role!='vendor_ue' else 'python3 -B -',timeout=90)
  stdin.write('ROOTPATH='+repr(ROOTS[role])+'\nROLE='+repr(role)+'\nFETCH='+repr(fetch)+'\n'+CODE)
  stdin.flush();stdin.channel.shutdown_write()
  output=stdout.read();code=stdout.channel.recv_exit_status()
  if code:raise RuntimeError('readonly_remote_failed_'+role)
  d=json.loads(output)
  for name,f in d['files'].items():
   raw=base64.b64decode(f.pop('data'));assert hashlib.sha256(raw).hexdigest()==f['sha256']
   dest=OUT/'source'/role/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
  (OUT/(role+'-source-receipt.json')).write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8',newline='\n')
  print(json.dumps({k:d[k] for k in ['role','all_radio_processes','radio_supervisors','git_head','git_status']},ensure_ascii=False))
  print(role,'main_sha256',d.get('main_sha256'),'files',len(d['files']))
  return d
 finally:client.close()

if __name__=='__main__':
 gnb=read('gnb',False)
 assert not gnb['all_radio_processes'] and not gnb['radio_supervisors'],'gNB host is occupied'
 ue=read('ue',True)
 assert not ue['all_radio_processes'] and not ue['radio_supervisors'],'UE host is occupied'
 read('vendor_ue',True)
