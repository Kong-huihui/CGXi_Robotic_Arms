"""Read-only supplier ELF symbol sizes; no execution of supplier binaries."""
from pathlib import Path
import base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
script='''import hashlib,json,pathlib,subprocess
paths=['/usr/local/lib/libdpdkrf.so','/home/oi/lfq/dpdkrf_v8ant/linux_drv/OAI_IF/libdpdkrf.so','/home/oi/lfq/oiwireless-ran-agent/cmake_targets/ran_build/build/liboai_dpdkrfdevif.so']
out=[]
for name in paths:
 p=pathlib.Path(name)
 if not p.exists():out.append({'path':name,'exists':False});continue
 q=subprocess.run(['nm','-D','-S',str(p)],capture_output=True,text=True)
 symbols=[]
 for line in q.stdout.splitlines():
  fields=line.split()
  if fields and fields[-1] in ['gDpdkBufTx','gDpdkBufRx','txBuf','rxBuf']:
   item={'raw':line}
   if len(fields)==4:
    addr=int(fields[0],16);size=int(fields[1],16)
    item.update(address=hex(addr),size_bytes=size,size_mib=size/1048576,rows_if_frame_1228800=size/(1228800*4),rows_if_frame_plus2048=size/((1228800+2048)*4),alignment_mod64=addr%64)
   symbols.append(item)
 out.append({'path':name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'symbols':symbols,'nm_exit':q.returncode})
print(json.dumps(out))
'''
encoded=base64.b64encode(script.encode()).decode()
result=run('vendor_gnb',"python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=30)
out=Path(__file__).with_name('native_gnb_ring_symbols.json')
out.write_text(json.dumps(result,indent=2),encoding='utf-8')
print(result.get('stdout',result))
