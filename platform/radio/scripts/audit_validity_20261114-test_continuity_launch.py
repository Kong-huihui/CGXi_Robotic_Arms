"""Pure structured-launch fault fixtures. No SSH, RF or production changes."""
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import redirect_stdout
import copy, hashlib, io, json, subprocess, sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from continuity_launch import LAUNCH
FILES={};LINKS={};DIRS=set();OPENED=[];SPAWNS=[];CHMOD=[]
HELPER=b'print("short dummy")\n'
R=PurePosixPath('/home/yuzhuo/fix_oran/hardware_migration_20261113')
W=R/'private/smoke';H=R/'scripts/continuity_monitor.py';L=W/'continuity-monitor-launch.log'

class VP(PurePosixPath):
    def resolve(self):
        value=str(self)
        for key in sorted(LINKS,key=len,reverse=True):
            if value==key or value.startswith(key+'/'):return VP(LINKS[key]+value[len(key):])
        return self
    def is_symlink(self):return str(self) in LINKS
    def exists(self):return str(self) in FILES or str(self) in DIRS or (self.is_symlink() and str(self.resolve()) in FILES)
    def is_file(self):return str(self) in FILES
    def is_dir(self):return str(self) in DIRS
    def read_bytes(self):return FILES[str(self)]
    def open(self,mode):
        assert mode=='xb'
        if self.exists() or self.is_symlink():raise FileExistsError(str(self))
        FILES[str(self)]=b'';out=io.BytesIO();OPENED.append((str(self),mode,out));return out

def reset():
    FILES.clear();LINKS.clear();DIRS.clear();OPENED.clear();SPAWNS.clear();CHMOD.clear()
    FILES[str(H)]=HELPER;DIRS.update([str(R),str(W)])
    return dict(root=str(R),role='gnb',case='smoke',seconds=690,helper_sha256=hashlib.sha256(HELPER).hexdigest())
def spawn(argv,**kwargs):
    SPAWNS.append((argv,kwargs));return SimpleNamespace(pid=4123)
def execute(v,popen=spawn):
    output=io.StringIO()
    with patch('pathlib.Path',VP),patch('os.chmod',lambda p,m:CHMOD.append((str(p),m))),\
         patch('subprocess.Popen',popen),redirect_stdout(output):
        exec(compile(LAUNCH,'<real-LAUNCH>','exec'),{'v':v,'json':json})
    return json.loads(output.getvalue())
tests=[]
def check(name,fn,expected=True):
    try:actual=fn() is not False
    except (AssertionError,ValueError,KeyError,FileExistsError,FileNotFoundError,OSError):actual=False
    tests.append(dict(test=name,expected_accept=expected,actual_accept=actual,passed=actual==expected))

v=reset();result=execute(v)
check('valid_structured_result',lambda:result==dict(role='gnb',case='smoke',pid=4123,
 command=[sys.executable,str(H),'gnb','smoke','--seconds','690'],log=str(L),helper_sha256=v['helper_sha256']))
check('exclusive_binary_log',lambda:OPENED[0][:2]==(str(L),'xb') and CHMOD==[(str(L),0o600)])
check('Popen_exact_kwargs_no_shell',lambda:set(SPAWNS[0][1])=={'stdin','stdout','stderr','start_new_session','cwd','close_fds'} and
 SPAWNS[0][1]['stdin']==subprocess.DEVNULL and SPAWNS[0][1]['stderr']==subprocess.STDOUT and
 SPAWNS[0][1]['start_new_session'] is True and SPAWNS[0][1]['close_fds'] is True and
 SPAWNS[0][1]['cwd']==VP(W) and SPAWNS[0][1]['stdout'] is OPENED[0][2])
for key,value in [('role','vendor_gnb'),('role','bad'),('case','../bad'),('case','a/b'),('case','x;id'),
 ('case',''),('case','x\n'),('seconds',True),('seconds','690'),('seconds',9),('seconds',3701),
 ('root','/tmp/other'),('root','/home/kong/fix_oran/hardware_migration_20261113'),('helper_sha256','0'*64)]:
    v=reset();v[key]=value;check('reject_value_'+key+'_'+repr(value),lambda v=v:execute(v),False)
    check('no_spawn_after_bad_'+key+'_'+repr(value),lambda:not SPAWNS)
for name,edit in [
 ('changed_helper',lambda:FILES.__setitem__(str(H),b'changed')),
 ('missing_helper',lambda:FILES.pop(str(H))),
 ('missing_work',lambda:DIRS.remove(str(W))),
 ('helper_symlink',lambda:LINKS.__setitem__(str(H),'/tmp/other')),
 ('work_symlink',lambda:LINKS.__setitem__(str(W),'/tmp/other')),
 ('parent_symlink',lambda:LINKS.__setitem__(str(R),'/tmp/other')),
 ('existing_launch_log',lambda:FILES.__setitem__(str(L),b'KEEP')),
 ('dangling_launch_log',lambda:LINKS.__setitem__(str(L),'/tmp/dangling')),
 ('ready_exists',lambda:FILES.__setitem__(str(W/'continuity-memory-ready.json'),b'KEEP')),
 ('summary_exists',lambda:FILES.__setitem__(str(W/'continuity-memory-summary.json'),b'KEEP')),
 ('jsonl_exists',lambda:FILES.__setitem__(str(W/'continuity-memory.jsonl'),b'KEEP')),
 ('ready_dangling',lambda:LINKS.__setitem__(str(W/'continuity-memory-ready.json'),'/tmp/dangling')),
 ('summary_dangling',lambda:LINKS.__setitem__(str(W/'continuity-memory-summary.json'),'/tmp/dangling')),
 ('jsonl_dangling',lambda:LINKS.__setitem__(str(W/'continuity-memory.jsonl'),'/tmp/dangling')),
]:
    v=reset();edit();check('reject_'+name,lambda v=v:execute(v),False)
    check('no_spawn_'+name,lambda:not SPAWNS)
def failure(*a,**k):raise OSError('simulated spawn failure')
v=reset();check('Popen_failure_is_not_success',lambda:execute(v,failure),False)
out=dict(passed=all(x['passed'] for x in tests),count=len(tests),tests=tests,
 launcher_sha256=hashlib.sha256((ROOT/'continuity_launch.py').read_bytes()).hexdigest(),RF=False,SSH=False)
Path(__file__).with_name('continuity-launch-fixtures.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:out[k] for k in ('passed','count','launcher_sha256')}))
print(json.dumps([x for x in tests if not x['passed']]))
assert out['passed']
