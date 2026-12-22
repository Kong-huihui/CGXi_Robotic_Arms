"""Register a one-frame inactivity interval in an owned gNB configuration."""
import argparse,base64,hashlib,json,shlex,sys
from pathlib import Path
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parents[1]))
from remote_ops import run
base='/home/yuzhuo/fix_oran/hardware_migration_20261113'
sha=lambda data:hashlib.sha256(data).hexdigest()

def remote(code):
    reply=run('gnb','sudo -n python3 -c '+shlex.quote(code),15)
    if reply.get('exit')!=0:raise RuntimeError(reply)
    return reply['stdout'].strip()

def once(text,old,new):
    if text.count(old)!=1:raise RuntimeError('Unexpected configuration source')
    return text.replace(old,new)

if __name__=='__main__':
    parser=argparse.ArgumentParser();act=parser.add_mutually_exclusive_group()
    act.add_argument('--install',action='store_true');act.add_argument('--restore',action='store_true')
    parser.add_argument('--control-al8',action='store_true',help='Build the two-AL8 candidate comparison from the one-frame configuration')
    args=parser.parse_args()
    original=(here.parent/'online_search/gnb_radio_session.py').read_bytes()
    assert sha(original)=='d55e78d32ef08d6fec4a3dc83f216698272cbef9e349b05887bd8a67bf73c118'
    raw=base64.b64decode(remote(f'import base64,pathlib;print(base64.b64encode(pathlib.Path({(base+"/private/blind48_lit_long/run.conf")!r}).read_bytes()).decode())'))
    before=sha(raw);assert before=='11d79e7b568fb4f69dd841d16effa012ed1ab9244bfe93006e49e50b4d0b95ec'
    old=b'ulsch_max_frame_inactivity  = 0;';new=b'ulsch_max_frame_inactivity  = 1;'
    updated=once(raw,old,new);after=sha(updated)
    text=original.decode();line="p.add_argument('--so101-control-al4',action='store_true')"
    text=once(text,line,line+"\np.add_argument('--so101-idle-frame',action='store_true')")
    line=" args=['-O',str(config),"
    text=once(text,line,f""" if a.so101_idle_frame:
  assert a.role=='gnb' and a.so101_control_al4 and a.so101_ul_mcs_range
  raw=config.read_bytes()
  assert hashlib.sha256(raw).hexdigest()=={before!r} and raw.count({old!r})==1
  raw=raw.replace({old!r},{new!r})
  assert hashlib.sha256(raw).hexdigest()=={after!r}
  config.write_bytes(raw)
"""+line)
    line="if a.so101_control_al4:\n assert a.role=='gnb'"
    text=once(text,line,"if a.so101_idle_frame:\n assert a.role=='gnb'\n manifest['experiment_options']['so101_idle_frames']=1\n"+line)
    compile(text,'radio_session.py','exec');candidate=text.encode()
    (here/'gnb_radio_session.py').write_bytes(candidate)
    plan=dict(before=sha(original),after=sha(candidate),config_before=before,config_after=after,parameter='ulsch_max_frame_inactivity',old=0,new=1)
    (here/'idle-plan.json').write_text(json.dumps(plan,indent=2)+'\n',newline='\n')
    backup_name='so101-idle-frame-20261120'
    if args.control_al8:
        backup_name='so101-two-al8-20261120'
        original=candidate;before=after
        old=b'uess_agg_levels = [0, 0, 4, 0, 0];';new=b'uess_agg_levels = [0, 0, 0, 2, 0];'
        after=sha(once(updated,old,new))
        line="p.add_argument('--so101-idle-frame',action='store_true')"
        text=once(text,line,line+"\np.add_argument('--so101-two-al8',action='store_true')")
        line=" args=['-O',str(config),"
        text=once(text,line,f""" if a.so101_two_al8:
  assert a.role=='gnb' and a.so101_idle_frame
  raw=config.read_bytes()
  assert hashlib.sha256(raw).hexdigest()=={before!r} and raw.count({old!r})==1
  raw=raw.replace({old!r},{new!r})
  assert hashlib.sha256(raw).hexdigest()=={after!r}
  config.write_bytes(raw)
"""+line)
        text=once(text,"manifest['experiment_options']['so101_uess_candidates']=[0,0,4,0,0]",
                  "manifest['experiment_options']['so101_uess_candidates']=[0,0,0,2,0] if a.so101_two_al8 else [0,0,4,0,0]")
        compile(text,'radio_session.py','exec');candidate=text.encode()
        (here/'gnb_two_al8.py').write_bytes(candidate)
        plan=dict(before=sha(original),after=sha(candidate),config_before=before,config_after=after,
                  candidates=[0,0,0,2,0],ue_specific_candidate_cce_upper_bound=16)
        (here/'al8-plan.json').write_text(json.dumps(plan,indent=2)+'\n',newline='\n')
    if args.install or args.restore:
        src,dst=(candidate,original) if args.restore else (original,candidate)
        code=f"""from pathlib import Path
import base64,os,hashlib,shutil,tempfile
p=Path({(base+'/scripts/radio_session.py')!r});assert p.resolve()==p
def idle():
 for f in Path('/proc').glob('[0-9]*/comm'):
  try:assert f.read_text().strip() not in ('nr-softmodem','nr-uesoftmodem')
  except FileNotFoundError:pass
idle();sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
assert sha(p)=={sha(src)!r}
backup=Path({(base+'/private/'+backup_name)!r});backup.mkdir(mode=0o700,exist_ok=True)
old=backup/'radio_session.before.py'
if not old.exists():shutil.copy2(p,old)
assert sha(old)=={sha(original)!r}
st=p.stat()
with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as file:
 t=Path(file.name);file.write(base64.b64decode({base64.b64encode(dst).decode()!r}));file.flush();os.fsync(file.fileno())
try:
 os.chmod(t,st.st_mode&0o777);os.chown(t,st.st_uid,st.st_gid)
 assert sha(t)=={sha(dst)!r};idle();os.replace(t,p)
finally:t.unlink(missing_ok=True)
"""
        remote(code)
    print(json.dumps(plan))
