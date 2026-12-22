"""Compare original supplier RX/TX semantics inside isolated reference builds only."""
from remote_ops import connect
import re,io
r='/home/yuzhuo/fix_oran/hardware_migration_20261113'
c=connect('gnb')
try:
 sf=c.open_sftp()
 for role in ['gnb','ue']:
  path=r+f'/reference-{role}/radio/DPDKRF/dpdkrf_oai.c'
  with sf.open(path,'rb') as f: current=f.read().decode()
  with sf.open(f'/home/yuzhuo/fix_oran/wang_{role}/ran/radio/DPDKRF/dpdkrf_oai.c','rb') as f: vendor=f.read().decode()
  sf.putfo(io.BytesIO(current.encode()),r+f'/backup/reference-{role}-adapter-before-original-io.c')
  for name,next_name in [('test_dpdkrf_read','test_dpdkrf_write'),('test_dpdkrf_write','trx_dpdkrf_set_trig')]:
   pattern=r'int32_t '+name+r'\s*\([\s\S]*?(?=(?:int32_t|int) '+next_name+r'\s*\()'
   old=re.search(pattern,vendor);assert old
   current,n=re.subn(pattern,lambda _:old.group(),current);assert n==1
  sf.putfo(io.BytesIO(current.encode()),path)
 print('Changed only reference RX/TX callbacks to supplier original semantics; defaults and own builds untouched')
finally:c.close()
