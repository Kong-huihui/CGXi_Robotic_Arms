"""Same hardware adapter with vendor UE PHY/MAC for a controlled comparison."""
from remote_ops import connect
import io
r='/home/yuzhuo/fix_oran/hardware_migration_20261113'
u='/home/kong/fix_oran/hardware_migration_20261113'
a=connect('gnb');b=connect('ue')
try:
 sa=a.open_sftp();sb=b.open_sftp()
 for name in ['dpdkrf_oai.c','dpdkrf_oai.h','dpdkrf_if.h','dpdkrf_timestamp.h','CMakeLists.txt']:
  with sb.open(u+'/ran/radio/DPDKRF/'+name,'rb') as f: content=f.read()
  if name=='CMakeLists.txt':
   content=content.replace(b'target_link_libraries(oai_dpdkrfdevif PRIVATE "${DPDKRF_LIBRARY}" PkgConfig::DPDK UTIL)',b'get_filename_component(ROLE_LIB_DIR "${DPDKRF_LIBRARY}" DIRECTORY)\ntarget_link_directories(oai_dpdkrfdevif PRIVATE "${ROLE_LIB_DIR}")\ntarget_link_libraries(oai_dpdkrfdevif PRIVATE dpdkrf PkgConfig::DPDK UTIL)')
  sa.putfo(io.BytesIO(content),r+'/reference-ue/radio/DPDKRF/'+name)
 with sb.open(u+'/driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so','rb') as f:
  sa.putfo(io.BytesIO(f.read()),r+'/reference-ue/libdpdkrf.so')
 with sa.open(r+'/reference-ue/CMakeLists.txt','r') as f: content=f.read().decode()
 content=content.replace('-march=native','-march=haswell')
 with sa.open(r+'/reference-ue/CMakeLists.txt','w') as f: f.write(content)
 with sa.open(r+'/.gitignore','a') as f: f.write('\n/reference-*/\n')
 print('Prepared vendor source with the same adapter; portable Haswell instruction set')
finally: a.close();b.close()
