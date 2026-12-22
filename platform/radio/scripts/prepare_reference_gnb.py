"""Isolate supplier gNB PHY/MAC with the current own-host hardware adapter."""
from remote_ops import connect
import posixpath
r='/home/yuzhuo/fix_oran/hardware_migration_20261113'
c=connect('gnb')
def command(cmd):
 _,out,err=c.exec_command(cmd,timeout=90)
 result=out.read().decode();error=err.read().decode()
 assert out.channel.recv_exit_status()==0,error
 return result
try:
 assert not command('pgrep -x nr-softmodem; true').strip()
 command(f'test ! -e {r}/reference-gnb && git clone --shared --single-branch /home/yuzhuo/fix_oran/wang_gnb/ran {r}/reference-gnb')
 sf=c.open_sftp()
 for name in ['dpdkrf_oai.c','dpdkrf_oai.h','dpdkrf_if.h','dpdkrf_timestamp.h','CMakeLists.txt']:
  with sf.open(r+'/ran/radio/DPDKRF/'+name,'rb') as f: content=f.read()
  if name=='CMakeLists.txt':
   content=content.replace(b'target_link_libraries(oai_dpdkrfdevif PRIVATE "${DPDKRF_LIBRARY}" PkgConfig::DPDK UTIL)',b'get_filename_component(ROLE_LIB_DIR "${DPDKRF_LIBRARY}" DIRECTORY)\ntarget_link_directories(oai_dpdkrfdevif PRIVATE "${ROLE_LIB_DIR}")\ntarget_link_libraries(oai_dpdkrfdevif PRIVATE dpdkrf PkgConfig::DPDK UTIL)')
  with sf.open(r+'/reference-gnb/radio/DPDKRF/'+name,'wb') as f: f.write(content)
 with sf.open(r+'/reference-gnb/CMakeLists.txt','r') as f: content=f.read().decode()
 with sf.open(r+'/reference-gnb/CMakeLists.txt','w') as f: f.write(content.replace('-march=native','-march=haswell'))
 command(f'git -C {r}/reference-gnb add -N radio/DPDKRF/dpdkrf_timestamp.h')
 print('Prepared reference gNB',command(f'git -C {r}/reference-gnb rev-parse HEAD').strip())
finally:c.close()
