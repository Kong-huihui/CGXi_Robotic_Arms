from pathlib import Path
import subprocess as s, shutil
from concurrent.futures import ThreadPoolExecutor
base=1247752192; end=10350019328
dest=Path('model/model.safetensors.partial')
assert dest.stat().st_size==base
def fill(t):
 idx,lo=t; file=Path(f'tmp/part-{idx:04d}');hi=min(end,lo+268435456)
 n=file.stat().st_size if file.exists() else 0
 if n==hi-lo:return
 assert n<hi-lo
 tmp=file.with_suffix('.extra')
 s.run(['curl','-fLsS','--retry','4','--connect-timeout','10','--max-time','560','--range',f'{lo+n}-{hi-1}', 'https://www.modelscope.cn/models/haodong123/Fast-RUA-4B-SFT/resolve/master/model.safetensors','-o',str(tmp)],check=True)
 assert tmp.stat().st_size==hi-lo-n
 with file.open('ab') as out,tmp.open('rb') as inp:shutil.copyfileobj(inp,out,2**22)
 tmp.unlink(); print(file,flush=True)
jobs=list(enumerate(range(base,end,268435456)))
with ThreadPoolExecutor(2) as pool:list(pool.map(fill,jobs))
with dest.open('ab') as out:
 for idx,lo in jobs: 
  part=Path(f'tmp/part-{idx:04d}'); assert out.tell()==lo
  with part.open('rb') as f:shutil.copyfileobj(f,out,2**22)
  part.unlink()
dest.rename(dest.with_suffix(''))
