"""Add an opt-in native OAI UL MCS range to the gNB launcher, with exact rollback."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from remote_ops import connect

ROOT = "/home/yuzhuo/fix_oran/hardware_migration_20261113"
PARENT = "2ea5ef4e63ed62ba13e3bc7b8d672a8ed1e0de61dc4a653179bc8946d39816d7"
OLD = "  ul_max_mcs                  = 28;"
NEW = "  ul_min_mcs = 6;\n  ul_max_mcs = 18;"


def insert(source, anchor, extra):
    if source.count(anchor) != 1:
        raise ValueError("Unexpected radio launcher layout")
    return source.replace(anchor, extra + anchor)


def prepare(source, config):
    sha = lambda value: hashlib.sha256(value).hexdigest()
    assert sha(config) == PARENT
    assert config.count(OLD.encode()) == 1 and b"ul_min_mcs" not in config
    filtered = sha(config.replace(OLD.encode(), NEW.encode()))
    start = "p.add_argument('--dl-min-mcs',type=int,default=0)\n"
    code = insert(source, start, "p.add_argument('--so101-ul-mcs-range',action='store_true')\n")
    transform = f""" if a.so101_ul_mcs_range:
  data=config.read_bytes()
  if hashlib.sha256(data).hexdigest()!={PARENT!r}:
   raise ValueError('SO101 adaptive UL range requires exact audited parent config')
  data=data.replace({OLD.encode()!r},{NEW.encode()!r})
  if hashlib.sha256(data).hexdigest()!={filtered!r}:
   raise ValueError('SO101 adaptive UL range config digest mismatch')
  config.write_bytes(data)
"""
    code = insert(code, " args=['-O',str(config),", transform)
    code = insert(code, "bind_ul_lower_band_only(manifest,config,a.ul_lower_band_only,a.rf_plan)\n",
                  "if a.so101_ul_mcs_range:\n assert a.role=='gnb'\n manifest['experiment_options']['so101_ul_mcs_range']=[6,18]\n")
    compile(code, "radio_session.py", "exec")
    return code.encode(), filtered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install',action='store_true')
    args = parser.parse_args()
    client=connect('gnb')
    def run(code):
        _, out, err = client.exec_command('sudo -n python3 -c '+shlex.quote(code), timeout=20)
        result=out.read()
        if out.channel.recv_exit_status():
            raise RuntimeError(err.read().decode())
        return result
    try:
        path = ROOT + '/scripts/radio_session.py'
        source=run(f"from pathlib import Path;import sys;sys.stdout.buffer.write(Path({path!r}).read_bytes())")
        cfg=ROOT+'/private/lat20_x310match/run.conf'
        config=run(f"from pathlib import Path;import sys;sys.stdout.buffer.write(Path({cfg!r}).read_bytes())")
        code, digest=prepare(source.decode(),config)
        before=hashlib.sha256(source).hexdigest()
        after=hashlib.sha256(code).hexdigest()
        dest=HERE/'gnb_ul_range'
        dest.mkdir(exist_ok=True)
        (dest/'radio_session.py').write_bytes(code)
        plan=dict(before=before,after=after,parent_config_sha256=PARENT,config_sha256=digest,
                  ul_min_mcs=6,ul_max_mcs=18,default_enabled=False)
        if args.install:
            common=f"""from pathlib import Path
import os,hashlib,shutil
p=Path({path!r})
def check_idle():
 for f in Path('/proc').glob('[0-9]*/comm'):
  try:
   if f.read_text().strip() in ('nr-softmodem','nr-uesoftmodem'):raise RuntimeError('Active radio')
  except FileNotFoundError:pass
check_idle()
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
assert p.resolve()==p and sha(p)=={before!r}
saved=p.parent.parent/'private'/'so101_ul_range_backup'
saved.mkdir(exist_ok=True)
old=saved/'radio_session.before.py'
if not old.exists():shutil.copy2(p,old)
assert sha(old)=={before!r}
"""
            # Do not deploy any config, credentials, received data or binaries.
            import base64
            install=common+f"""import base64
temp=p.with_name('.so101_ul_range_install_'+str(os.getpid()))
try:
 with temp.open('xb') as stream:stream.write(base64.b64decode({base64.b64encode(code).decode()!r}))
 shutil.copystat(p,temp)
 os.chown(temp,p.stat().st_uid,p.stat().st_gid)
 assert sha(temp)=={after!r}
 check_idle()
 os.replace(temp,p)
finally:temp.unlink(missing_ok=True)
"""
            run(install)
            plan['installed']=True
        (dest/'plan.json').write_text(json.dumps(plan,indent=2)+'\n',newline='\n')
        print(json.dumps(plan))
    finally:
        client.close()


if __name__=='__main__':main()
