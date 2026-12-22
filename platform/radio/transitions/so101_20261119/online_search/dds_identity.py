"""Identify the Fast DDS libraries mapped by the exact ROS bridge process while active."""
import concurrent.futures,json,re,shlex,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]))
from remote_ops import run

def inspect(role,case):
    user='yuzhuo' if role=='gnb' else 'kong'
    app='/home/yuzhuo/fix_oran/so101_on_dpdkrf_20261119' if role=='gnb' else '/home/kong/so101/on_dpdkrf_20261119'
    code="""from pathlib import Path
import json,hashlib,os,pwd
target=TARGET
found=[]
for p in Path('/proc').glob('[0-9]*'):
 try:
  if p.stat().st_uid!=os.getuid():continue
  cmd=(p/'cmdline').read_bytes().split(bytes([0]))
  if target.encode() in cmd and b'so101_edge.ros_bridge' in cmd:found.append(p)
 except (FileNotFoundError,ProcessLookupError,PermissionError):pass
assert len(found)==1
p=found[0];ticks=lambda:(p/'stat').read_text().rsplit(')',1)[1].split()[19]
start=ticks();libs={}
for line in (p/'maps').read_text().splitlines():
 parts=line.split()
 if len(parts)<6 or not parts[-1].startswith('/'):continue
 f=Path(parts[-1])
 if f.name.startswith(('libfastrtps.so','libfastcdr.so','librmw_fastrtps_cpp.so')):libs[str(f)]=None
assert sum('libfastrtps.so' in s for s in libs)==1
for name in libs:libs[name]=hashlib.sha256(Path(name).read_bytes()).hexdigest()
assert ticks()==start
print(json.dumps({'pid':int(p.name),'start_ticks':int(start),'user':pwd.getpwuid(os.getuid()).pw_name,'libraries':libs}))
""".replace('TARGET',repr(app+'/runtime/'+case+'-app/dds'))
    data=run(role,'nice -n 10 taskset -c 0,1 python3 -c '+shlex.quote(code),15)
    if data.get('exit')!=0:raise RuntimeError(role+': '+data.get('stderr','')[-400:])
    result=json.loads(data['stdout']);assert result['user']==user
    return role,result

if __name__=='__main__':
    case=sys.argv[1];assert re.fullmatch(r'blind\d\d_[a-z0-9_]+',case)
    with concurrent.futures.ThreadPoolExecutor(2) as ex:roles=dict(ex.map(lambda r:inspect(r,case),['gnb','ue']))
    (HERE/(case+'-dds.json')).write_text(json.dumps(roles,indent=2)+'\n',newline='\n')
    print({r:list(row['libraries']) for r,row in roles.items()})
