from remote_ops import connect, run
for role,user in [('gnb','yuzhuo'),('ue','kong')]:
 r=f'/home/{user}/fix_oran/hardware_migration_20261113'
 c=connect(role)
 try:
  with c.open_sftp() as sftp:
   for f in ['dpdkrf_ring.h','ring_test.c','patch_tx_ring.py']:
    sftp.put(f,r+'/scripts/'+f)
 finally: c.close()
 d=r+('/driver-source/OAI_IF' if role=='gnb' else '/driver-source/dpdkrf_v4/linux_drv/OAI_IF')
 command=f'python3 {r}/scripts/patch_tx_ring.py && cc -O2 -fsanitize=undefined,address {r}/scripts/ring_test.c -o {r}/private/ring_test && {r}/private/ring_test && PKG_CONFIG_PATH={r}/deps/lib/pkgconfig make -C {d} libdpdkrf.so > {r}/private/ring71-driver-build.log 2>&1'
 result=run(role,command,60)
 assert result.get('exit')==0,result
 print(role,result['stdout'].strip())
