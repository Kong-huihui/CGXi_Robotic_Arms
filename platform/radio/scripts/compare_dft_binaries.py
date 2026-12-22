from remote_ops import connect, run
from pathlib import Path
import concurrent.futures, json, shlex, sys
sys.stdout.reconfigure(encoding='utf-8')
targets={
 'gnb':['/home/yuzhuo/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/libdfts.so','/home/yuzhuo/fix_oran/hardware_migration_20261113/reference-gnb/build-reference/libdfts.so'],
 'ue':['/home/kong/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/libdfts.so','/home/kong/fix_oran/hardware_migration_20261113/reference-ue-bin/libdfts.so'],
 'vendor_gnb':['/home/oi/lfq/oiwireless-ran-agent/cmake_targets/ran_build/build/libdfts.so'],
 'vendor_ue':['/home/oi/lfq/oi-wireless-ran/cmake_targets/ran_build/build/libdfts.so']}
def probe(item):
 role,libs=item
 c=connect(role)
 try:
  with c.open_sftp() as sf: sf.put('dft_binary_probe.c','/tmp/oran_dft_binary_probe.c')
 finally:c.close()
 r=run(role,'cc -O2 -Wl,--export-dynamic /tmp/oran_dft_binary_probe.c -o /tmp/oran_dft_binary_probe -ldl -lm',30)
 assert r.get('exit')==0,r
 records=[]
 for lib in libs:
  r=run(role,'sha256sum '+shlex.quote(lib)+' && timeout 20 /tmp/oran_dft_binary_probe '+shlex.quote(lib),30)
  records.append({'role':role,'library':lib,'result':r})
 return records
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
 data=[r for group in ex.map(probe,targets.items()) for r in group]
Path('evidence/dft-binary-comparison.json').write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
for x in data: print(x['role'],x['library'],x['result'])
