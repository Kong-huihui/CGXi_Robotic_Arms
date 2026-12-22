"""Standalone extracted pack tests and syntax-only source check. No RF/build mutation."""
import base64,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
HERE=Path(__file__).resolve().parent
NAME='openair1/PHY/CODING/nrLDPC_coding/nrLDPC_coding_segment/nrLDPC_coding_segment_decoder.c'
source=(HERE/'preview'/NAME).read_text()
original=(HERE/'original-pack-loop.c.txt').read_text()
branch=(HERE/'candidate-pack-branch.c.txt').read_text()
init=source[source.index('int32_t nrLDPC_coding_init(void)'):source.index('int32_t nrLDPC_coding_shutdown(void)')]
test=r'''#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <immintrin.h>
#define simde__m128i __m128i
#define simde_mm_packs_epi16 _mm_packs_epi16
#define simde_mm_srai_epi16 _mm_srai_epi16
#define LOG_E(...) ((void)0)
#define LOG_I(...) ((void)0)
static uint8_t oai_ldpc_input_shift;
INIT
static void baseline(const int16_t *z,int8_t *l,unsigned Kc,unsigned Z) {
 struct {unsigned Z;} task={Z},*rdata=&task;
 const simde__m128i *pv=(const simde__m128i *)z;
 simde__m128i *pl=(simde__m128i *)l;
ORIGINAL
}
static void candidate(const int16_t *z,int8_t *l,unsigned Kc,unsigned Z,unsigned shift) {
 struct {unsigned Z,input_shift;} task={Z,shift},*rdata=&task;
 const simde__m128i *pv=(const simde__m128i *)z;
 simde__m128i *pl=(simde__m128i *)l;
BRANCH
}
static int8_t model(int16_t v,unsigned shift) {
 int32_t x=v;
 if(shift)x=x>=0?x/2:-((-x+1)/2);
 return x>127?127:x< -128?-128:x;
}
int main(void) {
 unsetenv("DPDKRF_LDPC_INPUT_SHIFT");assert(nrLDPC_coding_init()==0&&oai_ldpc_input_shift==0);
 setenv("DPDKRF_LDPC_INPUT_SHIFT","1",1);assert(nrLDPC_coding_init()==0&&oai_ldpc_input_shift==1);
 setenv("DPDKRF_LDPC_INPUT_SHIFT","0",1);assert(nrLDPC_coding_init()==0&&oai_ldpc_input_shift==0);
 const char *bad[]={"2","-1","01","1 ","",NULL};
 for(int i=0;bad[i];i++){setenv("DPDKRF_LDPC_INPUT_SHIFT",bad[i],1);assert(nrLDPC_coding_init()==-1);}
 int16_t z[68*384+16] __attribute__((aligned(16))),saved[68*384+16];
 int8_t a[68*384+16] __attribute__((aligned(16))),b[68*384+16] __attribute__((aligned(16)));
 unsigned tested=0,geometries=0;
 for(int start=-32768;start<=32767;start+=112) {
  for(int i=0;i<112;i++)z[i]=(int16_t)(start+i>32767?32767:start+i);
  memcpy(saved,z,112*sizeof(*z));baseline(z,a,52,2);
  candidate(z,b,52,2,0);assert(memcmp(a,b,112)==0);
  candidate(z,b,52,2,1);
  for(int i=0;i<112;i++){assert(b[i]==model(z[i],1));if(start+i<=32767)tested++;}
  assert(memcmp(z,saved,112*sizeof(*z))==0);
 }
 assert(tested==65536);
 unsigned zs[]={2,3,4,5,7,8,16,32,48,64,128,320,352,384};
 for(unsigned bg=1;bg<=2;bg++)for(unsigned zi=0;zi<sizeof(zs)/sizeof(zs[0]);zi++)for(unsigned ft=0;ft<3;ft++) {
  unsigned Z=zs[zi],Kc=bg==1?68:52,K=(bg==1?22:10)*Z,F=ft==0?0:ft==1?Z/3:K-2*Z;
  unsigned N=Kc*Z,L=(N/16+1)*16;
  for(unsigned i=0;i<L;i++)z[i]=(int16_t)((i*997u+71u)&65535u);
  memset(z,0,2*Z*sizeof(*z));memset(z+K-F,127,F*sizeof(*z));memcpy(saved,z,L*sizeof(*z));
  baseline(z,a,Kc,Z);candidate(z,b,Kc,Z,0);assert(memcmp(a,b,L)==0);
  candidate(z,b,Kc,Z,1);
  for(unsigned i=0;i<L;i++)assert(b[i]==model(z[i],1));
  for(unsigned i=0;i<2*Z;i++)assert(b[i]==0);
  for(unsigned i=K-F;i<K;i++)assert(b[i]==127);
  assert(memcmp(z,saved,L*sizeof(*z))==0);geometries++;
 }
 printf("{\"passed\":true,\"all_signed16_inputs\":%u,\"LDPC_geometry_cases\":%u,\"default_zero_byte_identical\":true,\"private_z_unchanged\":true,\"filler127_puncture0_preserved\":true}\n",tested,geometries);
}
'''.replace('INIT',init).replace('ORIGINAL',original).replace('BRANCH',branch)
(HERE/'extracted-pack-selftest.c').write_text(test)
payload={'source':source,'test':test}
remote=r'''import base64,json,pathlib,subprocess,tempfile,shlex,hashlib
data=json.loads(base64.b64decode(PAYLOAD));checks=[]
with tempfile.TemporaryDirectory(prefix='oai-ldpc-shift-') as temp:
 p=pathlib.Path(temp)
 if ROLE=='vendor_gnb':
  (p/'test.c').write_text(data['test'])
  c=subprocess.run(['nice','-n','19','gcc','-O1','-g','-D_GNU_SOURCE','-msse2','-fsanitize=address,undefined',str(p/'test.c'),'-o',str(p/'test')],capture_output=True,text=True,timeout=40)
  assert c.returncode==0,c.stderr
  c=subprocess.run([str(p/'test')],capture_output=True,text=True,timeout=20)
  checks.append({'mode':'extracted-native-SSE-pack-ASAN-UBSAN','exit':c.returncode,'stdout':c.stdout,'stderr':c.stderr});assert c.returncode==0,c.stderr
 else:
  ran=pathlib.Path('/home/yuzhuo/fix_oran/hardware_migration_20261113/ran');build=ran/'build-dpdkrf';name=NAME
  baseline_sha=hashlib.sha256((ran/name).read_bytes()).hexdigest();assert baseline_sha==BEFORE,baseline_sha
  f=p/'nrLDPC_coding_segment_decoder.c';f.write_text(data['source'])
  c=subprocess.run(['ninja','-C',str(build),'-t','commands'],capture_output=True,text=True,timeout=40)
  assert c.returncode==0,c.stderr
  cmds=[shlex.split(x)for x in c.stdout.splitlines()if ' -c 'in x and x.rstrip().endswith('/nrLDPC_coding_segment_decoder.c')]
  assert len(cmds)==1,len(cmds);old=cmds[0];new=[];i=0
  while i<len(old):
   if old[i]in('-o','-MF','-MT'):i+=2;continue
   if old[i]in('-MD','-MMD','-c'):i+=1;continue
   new.append(str(f)if old[i].endswith('/nrLDPC_coding_segment_decoder.c')else old[i]);i+=1
  if pathlib.Path(new[0]).name=='ccache':new=new[1:]
  c=subprocess.run(['nice','-n','19',new[0],'-I'+str((ran/name).parent),*new[1:],'-fsyntax-only'],cwd=build,capture_output=True,text=True,timeout=40)
  checks.append({'mode':'actual-source-SIMDe-flags-syntax-only','exit':c.returncode,'stderr':c.stderr,'baseline_sha256':baseline_sha,'no_object_or_link':True});assert c.returncode==0,c.stderr
print(json.dumps({'checks':checks,'temporary_directory_removed_at_return':True,'RF_started':False}))
'''
before=json.loads((HERE/'design.json').read_text())['before_sha256']
for role in (sys.argv[1:] or ('vendor_gnb','gnb')):
 assert role in ('vendor_gnb','gnb')
 code=remote.replace('PAYLOAD',repr(base64.b64encode(json.dumps(payload).encode()).decode())).replace('ROLE',repr(role)).replace('NAME',repr(NAME)).replace('BEFORE',repr(before))
 client=connect(role)
 try:
  stdin,stdout,stderr=client.exec_command('python3 -',timeout=110);stdin.write(code);stdin.channel.shutdown_write()
  output=stdout.read().decode();error=stderr.read().decode();status=stdout.channel.recv_exit_status()
  report={'role':role,'exit':status,'stderr':error}
  try:report['result']=json.loads(output)
  except ValueError:report['stdout']=output
  (HERE/('validation-'+role+'.json')).write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True);assert status==0,report
 finally:client.close()
