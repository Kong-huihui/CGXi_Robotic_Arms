import concurrent.futures as fu
import subprocess as sp
import sys,requests,time
from pathlib import Path
import shlex
size=49894746016
chunk=64*1024**2
file='model-00001-of-00002.safetensors'
url='https://www.modelscope.cn/models/haodong123/Fast-RUA-27B-RL/resolve/master/'+file
remote="""import sys,os,pathlib
p=pathlib.Path('rua/model/model-00001-of-00002.safetensors.partial')
lo,length=map(int,sys.argv[1:])
mark=p.with_name('.'+p.stem+'.'+str(lo))
if mark.exists() or not p.exists():sys.exit(22)
b=sys.stdin.buffer.read(length)
assert len(b)==length
with p.open('r+b') as f:
 f.seek(lo)
 assert f.write(b)==len(b)
mark.touch()"""
def part(i):
    lo=chunk*i
    hi=min(lo+chunk,size)
    with requests.get(url,headers={'Range':f'bytes={lo}-{hi-1}'},timeout=110,stream=True) as r:
        assert r.status_code==206 and r.headers['Content-Range']==f'bytes {lo}-{hi-1}/{size}'
        data=r.content
        assert len(data)==hi-lo
        cmd='cd /home/ysy/CGxi && test "$(pwd -P)" = /home/ysy/CGxi && ./server.sh python -B -c '+shlex.quote(remote)+f' {lo} {len(data)}'
        result=sp.run(['ssh','-T','-oBatchMode=yes','-oUpdateHostKeys=no','219.223.251.229',cmd],input=data,timeout=120)
        if result.returncode==22:return False
        result.check_returncode()
    print(i,round(time.time()-start,1),flush=True)
    return True
start=time.time()
with fu.ThreadPoolExecutor(7) as pool:
    jobs=iter(range(int(sys.argv[1]),int(sys.argv[2]),-1))
    pending={pool.submit(part,next(jobs)) for _ in range(7)}
    while pending:
        done,pending=fu.wait(pending,return_when=fu.FIRST_COMPLETED)
        for f in done:
            try:
                if not f.result():sys.exit(0)
            except Exception as e:
                print(type(e).__name__,flush=True)
            i=next(jobs,None)
            if i:pending.add(pool.submit(part,i))
