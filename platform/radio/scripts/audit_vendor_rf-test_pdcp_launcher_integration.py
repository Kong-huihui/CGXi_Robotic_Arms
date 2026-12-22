"""Execute actual preparation/gate code with fake files and processes. No RF/SSH."""
from pathlib import Path,PurePosixPath
import ast,hashlib,io,json,re,stat,sys,types,unittest,contextlib,time
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from pdcp_reordering_config import configure_pdcp_reordering,read_pdcp_reordering,verify_ue_pdcp_reordering

platform=(ROOT/'platform_control.py').read_text(encoding='utf-8')
radio=(ROOT/'radio_session.py').read_text(encoding='utf-8')
tree=ast.parse(platform)
gate_node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='pdcp_gate_code')
roots_node=next(n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='ROOTS' for x in n.targets))
gate_ns={'re':re}
exec(compile(ast.Module(body=[roots_node,gate_node],type_ignores=[]),'<gate generator>','exec'),gate_ns)
gate_code=gate_ns['pdcp_gate_code']
helper_bytes=(ROOT/'pdcp_reordering_config.py').read_bytes()
sha=lambda b:hashlib.sha256(b).hexdigest()

def xml(ms):
 return '<RadioBearerConfig><drb-ToAddModList><DRB-ToAddMod><drb-Identity>1</drb-Identity><pdcp-Config><t-Reordering><ms'+str(ms)+'/></t-Reordering></pdcp-Config></DRB-ToAddMod></drb-ToAddModList></RadioBearerConfig>'

def gate(role='ue',ms=100,corruption=None):
 root=gate_ns['ROOTS'][role];case='pdcpfixture';work=root+'/private/'+case
 exe=root+'/ran/build-dpdkrf/'+('nr-uesoftmodem' if role=='ue' else 'nr-softmodem')
 command=['taskset','-c','6-11',exe]+(['--log_config.ASN1_debug','1'] if role=='ue' else ['-O',work+'/run.conf'])
 log=work+'/radio.log';config=work+'/run.conf';helper=root+'/scripts/pdcp_reordering_config.py'
 data={exe:b'FAKE ELF NOT EXECUTABLE',helper:helper_bytes,log:('SECRET_NAS_DO_NOT_PRINT\n'+xml(ms)).encode(),
       config:configure_pdcp_reordering('',ms).encode(),work+'/radio.pid':b'99',
       '/proc/99/stat':('99 (fake modem) '+' '.join(['S']+['0']*18+['12345']+['0']*5)).encode(),
       '/proc/99/cmdline':b'\0'.join(x.encode() for x in command[3:])+b'\0'}
 links={'/proc/99/cwd':work,'/proc/99/exe':exe,'/proc/99/fd/1':log,'/proc/99/fd/2':log}
 binding={'case':case,'expected_ms':ms,'helper_sha256':sha(helper_bytes),'pid':99,'start_ticks':12345,
          'log_path':log,'log_identity':[1,22]}
 manifest={'role':role,'command':command,'files':{exe:sha(data[exe]),config:sha(data[config])},'pdcp_verification':binding}
 if corruption=='case':binding['case']='other'
 if corruption=='role':manifest['role']='gnb' if role=='ue' else 'ue'
 if corruption=='pid':binding['pid']=100
 if corruption=='start':binding['start_ticks']=12346
 if corruption=='helper':data[helper]=b'changed helper'
 if corruption=='executable':data[exe]=b'changed ELF'
 if corruption=='cwd':links['/proc/99/cwd']=root+'/private/oldcase'
 if corruption=='cmdline':data['/proc/99/cmdline']+=b'--other\0'
 if corruption=='stdout':links['/proc/99/fd/1']=config
 if corruption=='log_inode':binding['log_identity']=[1,23]
 if corruption=='log_path':binding['log_path']=root+'/private/oldcase/radio.log'
 if corruption=='log_symlink':links[log]=log+'.alternate';data[log+'.alternate']=data[log]
 if corruption=='wrong_timer':data[log]=xml(200 if ms==100 else 100).encode()
 if corruption=='missing_xml':data[log]=b'SECRET_ONLY'
 if corruption=='incomplete_xml':data[log]+=b'<RadioBearerConfig>'
 if corruption=='wrong_config':data[config]=configure_pdcp_reordering('',200 if ms==100 else 100).encode()
 if corruption=='config_path':command[command.index('-O')+1]=root+'/private/oldcase/run.conf'
 data[work+'/manifest.json']=json.dumps(manifest).encode()
 class P(PurePosixPath):
  def resolve(self):return P(links.get(str(self),str(self)))
  def is_symlink(self):return str(self) in links
  def read_bytes(self):return data[str(self.resolve())]
  def read_text(self,*args,**kwargs):return self.read_bytes().decode()
  def write_text(self,text,*args,**kwargs):data[str(self)]=text.encode()
  def stat(self):
   target=str(self.resolve())
   return types.SimpleNamespace(st_dev=1,st_ino=22 if target==log else 99,st_mode=stat.S_IFREG|0o600,st_size=len(data[target]))
  def open(self,*args,**kwargs):
   handle=io.StringIO(self.read_text());handle.fileno=lambda:100
   return handle
 gate_tree=ast.parse(gate_code(role,case,ms))
 gate_tree.body=[n for n in gate_tree.body if not isinstance(n,(ast.Import,ast.ImportFrom))]
 ns={'Path':P,'hashlib':hashlib,'json':json,'os':types.SimpleNamespace(fstat=lambda fd:P(log).stat()),
     'stat':stat,'sys':types.SimpleNamespace(path=[]),'time':time,
     'read_pdcp_reordering':read_pdcp_reordering,'verify_ue_pdcp_reordering':verify_ue_pdcp_reordering}
 capture=io.StringIO()
 with contextlib.redirect_stdout(capture):exec(compile(gate_tree,'<actual remote gate>','exec'),ns)
 result=json.loads(data[work+'/pdcp-verification.json'])
 assert 'SECRET' not in capture.getvalue() and 'RadioBearerConfig' not in capture.getvalue()
 return result

def prep(role,options):
 old_test=(ROOT/'audit_vendor_rf/check_reference_launcher.py').read_text(encoding='utf-8')
 source=ast.get_source_segment(old_test,next(n for n in ast.parse(old_test).body if isinstance(n,ast.FunctionDef) and n.name=='simulate'))
 source=source.replace("files={};links={};dirs=set()", "files={root+'/scripts/pdcp_reordering_config.py':helper_bytes};links={};dirs=set()")
 source=source.replace("return env['manifest']", "return env['manifest'],files")
 import argparse
 ns={'PurePosixPath':PurePosixPath,'argparse':argparse,'ast':ast,'hashlib':hashlib,'json':json,'re':re,'sys':sys,'types':types,
     'helper_bytes':helper_bytes,'sha':{'gnb':'660c7664237e91d0762501941e5968c15a20f1aeb5b94b8d7350eaa4462ed22a','ue':'1743127e566b660d8249b6c7012c8b012cdd4c0a4647bb60a11842f6b17de30f'}}
 exec(source,ns)
 return ns['simulate'](radio,role,options)

def platform_run(options,verified=True):
 calls=[];tunnel=0
 def fake_run(role,command,timeout):
  nonlocal tunnel
  calls.append((role,command));output=''
  if 'test ! -e' in command:output='NEW'
  elif command.startswith('nohup'):output='1234'
  elif 'ip -o -4 addr show oaitun_ue1' in command:
   tunnel+=1;output='' if tunnel==1 else 'inet 10.45.0.2/24'
  elif 'pdcp-verification.json' in command:
   output=json.dumps({'state_verified':verified,'status':'verified' if verified else 'received_timer_mismatch'})
  return {'exit':0,'stdout':output,'stderr':''}
 with patch.dict(sys.modules,{'remote_ops':types.SimpleNamespace(run=fake_run)}),patch.object(sys,'argv',['platform_control.py','start','pdcpfixture',*options]),patch.object(time,'sleep'),contextlib.redirect_stdout(io.StringIO()) as out:
  exec(compile(platform,'<actual platform>','exec'),{'__file__':str(ROOT/'platform_control.py')})
 return calls,out.getvalue()

class Tests(unittest.TestCase):
 def test_success_both_roles_timers(self):
  for role in ('gnb','ue'):
   for ms in (100,200):self.assertTrue(gate(role,ms)['state_verified'])
 def test_identity_rejections(self):
  for bad in ('case','role','pid','start','helper','executable','cwd','cmdline','stdout','log_inode','log_path','log_symlink'):
   with self.subTest(bad=bad):
    with self.assertRaises(AssertionError):gate(corruption=bad)
 def test_gnb_config_rejections(self):
  for bad in ('wrong_config','config_path'):
   with self.subTest(bad=bad):
    with self.assertRaises(AssertionError):gate('gnb',corruption=bad)
 def test_received_negative_records(self):
  for bad in ('wrong_timer','missing_xml','incomplete_xml'):
   self.assertFalse(gate(corruption=bad)['state_verified'])
 def test_preparation(self):
  for role in ('gnb','ue'):
   baseline,basefiles=prep(role,[])
   self.assertNotIn('pdcp_verification',baseline)
   self.assertNotIn('pdcp_reordering_ms',baseline['experiment_options'])
   self.assertNotIn('--log_config.ASN1_debug',baseline['command'])
   for ms in (100,200):
    record,files=prep(role,['--pdcp-reordering-ms',str(ms)])
    self.assertEqual(record['pdcp_verification']['expected_ms'],ms)
    if role=='ue':
     args=record['command'];self.assertEqual(args.count('--log_config.ASN1_debug'),1)
     self.assertEqual(args[args.index('--log_config.ASN1_debug')+1],'1')
    else:
     config=next(k for k in files if k.endswith('/run.conf'))
     self.assertEqual(read_pdcp_reordering(files[config].decode()),ms)
     self.assertTrue(files[config].startswith(basefiles[config]))
 def test_reference_rejected(self):
  for role in ('gnb','ue'):
   with self.assertRaises(AssertionError):prep(role,['--pdcp-reordering-ms','100','--'+role+'-reference'])
 def test_platform_default_and_forwarding(self):
  baseline,output=platform_run([])
  self.assertIn('PDU_SESSION_READY',output)
  self.assertTrue(all('pdcp-reordering' not in cmd and 'pdcp-verification' not in cmd for _,cmd in baseline))
  for ms in (100,200):
   calls,output=platform_run(['--pdcp-reordering-ms',str(ms)])
   launches=[cmd for _,cmd in calls if cmd.startswith('nohup')]
   self.assertEqual(len(launches),2)
   self.assertTrue(all('--pdcp-reordering-ms '+str(ms) in cmd for cmd in launches))
   self.assertLess(output.index('UE_PDCP_REORDERING_VERIFIED'),output.index('PDU_SESSION_READY'))
 def test_platform_negative_stops_before_ready(self):
  with self.assertRaises(AssertionError):platform_run(['--pdcp-reordering-ms','200'],False)

if __name__=='__main__':unittest.main()
