"""Prepare or apply an opt-in OAI search-space configuration, leaving the gNB binary intact."""
import argparse,base64,hashlib,json,shlex,sys
from pathlib import Path
A=Path(__file__).resolve().parent
sys.path.insert(0,str(A.parents[1]))
from remote_ops import connect
R='/home/yuzhuo/fix_oran/hardware_migration_20261113'
old='uess_agg_levels = [0, 4, 0, 0, 0];'
new='uess_agg_levels = [0, 0, 4, 0, 0];'
def sha(b):return hashlib.sha256(b).hexdigest()
def edit(text,a,b):
    assert text.count(a)==1,a
    return text.replace(a,b)
def main():
    arg=argparse.ArgumentParser();arg.add_argument('--install',action='store_true');arg.add_argument('--restore',action='store_true');args=arg.parse_args()
    c=connect('gnb');path=R+'/scripts/radio_session.py'
    def run(code):
        _,o,e=c.exec_command('sudo -n python3 -c '+shlex.quote(code),timeout=20);v=o.read()
        assert o.channel.recv_exit_status()==0,e.read().decode()[-850:];return v
    try:
        base=(A.parent/'latency_review/gnb_ul_range/radio_session.py').read_bytes().replace(b'\r\n',b'\n')
        cfg={}
        for case,digest in [('blind40_replay','2ea5ef4e63ed62ba13e3bc7b8d672a8ed1e0de61dc4a653179bc8946d39816d7'),('blind42_ulrange','c94a4d48ebdab8c0490632393d472be526f59e49a97523a36040baa1be0ad538')]:
            raw=run(f'import pathlib,sys;sys.stdout.buffer.write(pathlib.Path({(R+"/private/"+case+"/run.conf")!r}).read_bytes())')
            assert sha(raw)==digest
            cfg[digest]=sha(edit(raw.decode(),old,new).encode())
        text=base.decode()
        anchor="p.add_argument('--so101-ul-mcs-range',action='store_true')"
        text=edit(text,anchor,anchor+"\np.add_argument('--so101-control-al4',action='store_true')")
        before=" if a.uess_al2_candidates is not None:\n  from pdcch_candidate_profile import configure as configure_candidates\n  config.write_text(configure_candidates(config.read_text(),a.uess_al2_candidates))"
        text=edit(text,before,before+"""
 elif a.so101_control_al4:
  from pdcch_candidate_profile import configure as configure_candidates
  config.write_text(configure_candidates(config.read_text(),4))""")
        anchor=" args=['-O',str(config),"
        text=edit(text,anchor,f""" if a.so101_control_al4:
  assert a.role=='gnb' and a.uess_al2_candidates is None and a.gnb_ul_outcome_diag
  raw=config.read_bytes();parent=hashlib.sha256(raw).hexdigest();registered={cfg!r}
  assert parent in registered and raw.count({old.encode()!r})==1
  changed=raw.replace({old.encode()!r},{new.encode()!r})
  assert hashlib.sha256(changed).hexdigest()==registered[parent]
  config.write_bytes(changed)
"""+anchor)
        anchor="if a.so101_ul_mcs_range:\n assert a.role=='gnb'"
        text=edit(text,anchor,"if a.so101_control_al4:\n assert a.role=='gnb'\n manifest['experiment_options']['so101_uess_candidates']=[0,0,4,0,0]\n"+anchor)
        compile(text,path,'exec')
        (A/'gnb_radio_session.py').write_text(text,newline='\n')
        plan={'before':sha(base),'after':sha(text.encode()),'config_digests':cfg,'explicit_uess':[0,0,4,0,0],'conservative_monitored_candidates_with_type0':29,'conservative_nonoverlapping_CCE_with_type0':52,'per_UE_UL_DCI_budget':2}
        (A/'pdcch-plan.json').write_text(json.dumps(plan,indent=2)+'\n',newline='\n')
        if args.install or args.restore:
            a,b=(text.encode(),base) if args.restore else (base,text.encode())
            cmd=f"""from pathlib import Path
import os,hashlib,base64,shutil,tempfile
p=Path({path!r})
assert p.resolve()==p
def idle():
 for f in Path('/proc').glob('[0-9]*/comm'):
  try: assert f.read_text().strip() not in ('nr-softmodem','nr-uesoftmodem')
  except FileNotFoundError: pass
idle()
assert hashlib.sha256(p.read_bytes()).hexdigest()=={sha(a)!r}
backup=p.parent.parent/'private/so101-pdcch-al4-20261120'
backup.mkdir(mode=0o700,exist_ok=True)
saved=backup/'radio_session.before.py'
if not saved.exists():shutil.copy2(p,saved)
assert hashlib.sha256(saved.read_bytes()).hexdigest()=={sha(base)!r}
with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
 tmp=Path(f.name);f.write(base64.b64decode({base64.b64encode(b).decode()!r}));f.flush();os.fsync(f.fileno())
try:
 st=p.stat();os.chmod(tmp,st.st_mode&0o777);os.chown(tmp,st.st_uid,st.st_gid)
 assert hashlib.sha256(tmp.read_bytes()).hexdigest()=={sha(b)!r}
 idle();os.replace(tmp,p)
finally:tmp.unlink(missing_ok=True)
"""
            run(cmd)
        print(json.dumps(plan))
    finally:c.close()
if __name__=='__main__':main()
