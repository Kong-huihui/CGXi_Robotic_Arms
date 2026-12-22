"""Read ELF constants addressed by table initializer; no machine code execution."""
from pathlib import Path
import sys,json,re,base64
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
out=Path(__file__).resolve().parent
for role in ['vendor_gnb','gnb']:
 d=out/('gnb_amplitude_'+role);m=json.loads((d/'manifest.json').read_text(encoding='utf-8'))
 addresses=sorted(set(int(a,16)for a in re.findall(r'# ([0-9a-f]+)',(d/'nr_generate_modulation_table.asm').read_text(encoding='utf-8'))))
 code=r'''import struct,json,hashlib,math,datetime
p=PATH
with open(p,'rb')as f:data=f.read()
assert data[:6]==b'\x7fELF\x02\x01'
phoff=struct.unpack_from('<Q',data,32)[0];entsize,num=struct.unpack_from('<HH',data,54)
segments=[struct.unpack_from('<IIQQQQQQ',data,phoff+i*entsize)for i in range(num)]
result={}
for addr in ADDRESSES:
 for typ,flags,off,va,pa,fs,ms,align in segments:
  if typ==1 and va<=addr and addr+32<=va+fs:
   b=data[off+addr-va:off+addr-va+32]
   floats=struct.unpack('<8f',b)
   result[hex(addr)]={'hex':b.hex(),'int16':struct.unpack('<16h',b),'float32':[v if math.isfinite(v)else None for v in floats]};break
print(json.dumps({'read_only':True,'no_elf_execution':True,'collected_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'elf_sha256':hashlib.sha256(data).hexdigest(),'constants':result}))
'''.replace('PATH',repr(m['binary'])).replace('ADDRESSES',repr(addresses)).replace("b'\\x7fELF\\x02\\x01'","b'\x7fELF\x02\x01'")
 c=connect(role)
 try:
  cmd="python3 -c 'import base64;exec(base64.b64decode(\""+base64.b64encode(code.encode()).decode()+"\"))'"
  si,so,se=c.exec_command(cmd,timeout=20);raw=so.read().decode();err=se.read().decode();rc=so.channel.recv_exit_status();assert rc==0,(rc,err)
 finally:c.close()
 r=json.loads(raw);r['same_elf_as_disassembly']=r['elf_sha256']==(d/'elf-sha256.txt').read_text().split()[0]
 (d/'table_constants.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
 print(role,'same_elf',r['same_elf_as_disassembly'],'constants',len(r['constants']))
 print({a:v['float32']for a,v in r['constants'].items()if any(x is not None and (abs(x-32768)<1 or .05<abs(x)<.72)for x in v['float32'])})
