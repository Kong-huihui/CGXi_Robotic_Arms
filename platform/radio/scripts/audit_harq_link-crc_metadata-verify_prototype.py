"""Read-only source syntax plus standalone temporary tests; no modem build/RF."""
import base64,json,shlex,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
HERE=Path(__file__).resolve().parent;PARENT=HERE.parent
header=(HERE/'preview/common/utils/nr/nr_harq_link_diag.h').read_text()
source=(HERE/'preview/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c').read_text()
test=(PARENT/'selftest.c').read_text().replace('#define OAI_HARQ_DIAG_SITE "SELFTEST"','#define OAI_HARQ_DIAG_SITE "SELFTEST"\n#ifdef TEST_CRC_META\n#define OAI_HARQ_DIAG_CRC_META 1\n#endif')
test=test.replace('  nr_hq_print_status("test", 6, 0, 0);','''#ifdef TEST_CRC_META
  off.tag = HQ_UE_CRC;
  off.cb_ok_mask = UINT32_C(1) << 31;
  off.cb_bitmap_n = 32;
  off.cb_e = 15720; off.cb_e2 = 15726; off.first_cb_e2 = 3;
  nr_hq_print_event(&off);
  assert(nr_hq_state.output_errors == 0);
  assert(sizeof(off) == 280);
#else
  assert(sizeof(off) == 160);
#endif
  nr_hq_print_status("test", 6, 0, 0);''')
(HERE/'standalone-selftest.c').write_text(test)
payload={'header':header,'source':source,'test':test}
remote=r'''import base64,json,os,pathlib,shlex,subprocess,tempfile
data=json.loads(base64.b64decode(PAYLOAD))
checks=[]
with tempfile.TemporaryDirectory(prefix='oai-crc-meta-') as temp:
 p=pathlib.Path(temp)
 if ROLE=='vendor_gnb':
  (p/'nr_harq_link_diag.h').write_text(data['header']);(p/'test.c').write_text(data['test'])
  for mode in ('base','meta'):
   flags=['-DTEST_CRC_META'] if mode=='meta' else []
   c=subprocess.run(['nice','-n','19','gcc','-O1','-g','-D_GNU_SOURCE','-fsanitize=address,undefined','-pthread',*flags,str(p/'test.c'),'-o',str(p/mode)],capture_output=True,text=True,timeout=40)
   assert c.returncode==0,c.stderr
   c=subprocess.run([str(p/mode)],capture_output=True,text=True,timeout=20)
   checks.append({'mode':mode,'exit':c.returncode,'stdout':c.stdout,'stderr':c.stderr})
   assert c.returncode==0,c.stderr
 else:
  ran=pathlib.Path('/home/yuzhuo/fix_oran/hardware_migration_20261113/ran');build=ran/'build-dpdkrf'
  h=p/'common/utils/nr/nr_harq_link_diag.h';h.parent.mkdir(parents=True);h.write_text(data['header'])
  s=p/'nr_dlsch_decoding.c';s.write_text(data['source'])
  c=subprocess.run(['ninja','-C',str(build),'-t','commands','nr-uesoftmodem'],capture_output=True,text=True,timeout=40)
  assert c.returncode==0,c.stderr
  commands=[shlex.split(x)for x in c.stdout.splitlines()if ' -c ' in x and x.rstrip().endswith('/nr_dlsch_decoding.c')]
  assert len(commands)==1,len(commands)
  old=commands[0];new=[];i=0
  while i<len(old):
   if old[i]in('-o','-MF','-MT'):i+=2;continue
   if old[i]in('-MD','-MMD','-c'):i+=1;continue
   new.append(str(s)if old[i].endswith('/nr_dlsch_decoding.c')else old[i]);i+=1
  if pathlib.Path(new[0]).name=='ccache':new=new[1:]
  new=[new[0],'-I'+str(p),*new[1:],'-fsyntax-only']
  c=subprocess.run(['nice','-n','19',*new],cwd=build,capture_output=True,text=True,timeout=45)
  checks.append({'mode':'actual-current-gNB-headers-UE-syntax-only','exit':c.returncode,'stderr':c.stderr,'no_object_or_link':True})
  assert c.returncode==0,c.stderr
print(json.dumps({'checks':checks,'temporary_directory_removed_at_return':True,'RF_started':False}))
'''
for role in (sys.argv[1:] or ('vendor_gnb','gnb')):
    assert role in ('vendor_gnb','gnb')
    code=remote.replace('PAYLOAD',repr(base64.b64encode(json.dumps(payload).encode()).decode())).replace('ROLE',repr(role))
    client=connect(role)
    try:
        stdin,stdout,stderr=client.exec_command('python3 -',timeout=110)
        stdin.write(code);stdin.channel.shutdown_write()
        output=stdout.read().decode();error=stderr.read().decode();status=stdout.channel.recv_exit_status()
        report={'role':role,'exit':status,'stderr':error}
        try:report['result']=json.loads(output)
        except ValueError:report['stdout']=output
        (HERE/('validation-'+role+'.json')).write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report),flush=True)
        assert status==0,report
    finally:client.close()
