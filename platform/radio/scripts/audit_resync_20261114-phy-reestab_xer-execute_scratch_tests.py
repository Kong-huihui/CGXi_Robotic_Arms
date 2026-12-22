"""Explicitly authorized RF-off private tests only; never installs anything."""
from pathlib import Path
import base64, datetime, hashlib, json, shlex, sys
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from remote_ops import connect

REMOTE = "/home/kong/fix_oran/hardware_migration_20261113"

def main():
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    scratch = REMOTE + "/private/reestab-xer-test-" + stamp
    files = {name: base64.b64encode((HERE / name).read_bytes()).decode() for name in ["fixture_generated.c", "run_real_asn_tests.py"]}
    code = r'''
from pathlib import Path
import base64, hashlib, json, os, subprocess
root=Path(ROOT); stage=Path(STAGE); files=FILES
os.umask(0o077)
for proc in Path('/proc').glob('[0-9]*'):
 try:
  if (proc/'comm').read_text().strip() in ('nr-uesoftmodem','nr-softmodem','lte-uesoftmodem','lte-softmodem'):
   raise RuntimeError('RF process active')
  if any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (proc/'cmdline').read_bytes().split(b'\0') if x):
   raise RuntimeError('RF supervisor active')
 except (FileNotFoundError,ProcessLookupError): pass
assert stage.parent == root/'private' and not stage.exists()
build=root/'ran/build-dpdkrf'; include=build/'openair2/RRC/NR/MESSAGES'; library=include/'libasn1_nr_rrc.a'
paths=[root/'ran/openair2/RRC/NR/MESSAGES/asn1_msg.c',root/'ran/openair2/RRC/NR_UE/rrc_UE.c',build/'nr-uesoftmodem',library]
paths += sorted((root/'scripts').glob('*.py')) + sorted((root/'scripts').glob('*registry*.json'))
paths += sorted(build.glob('*.so'))
def snapshot():
 return {str(p):{'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'mode':p.stat().st_mode&0o7777,'uid':p.stat().st_uid,'gid':p.stat().st_gid} for p in paths}
before=snapshot()
assert before[str(paths[0])]['sha256']=='26eaf2d19f08b7a5754fb31f6a41a02e8c933d7cc4fbfff32b52262328990823'
assert before[str(build/'nr-uesoftmodem')]['sha256']=='8d35db24f609b70c4424bb61bd3bed5ad6e592e8a096785da6ccc4413da99c97'
stage.mkdir(mode=0o700)
(stage/'protected-before.json').write_text(json.dumps(before,indent=2))
for name,data in files.items():
 assert name in ('fixture_generated.c','run_real_asn_tests.py')
 (stage/name).write_bytes(base64.b64decode(data))
runs=[]
try:
 for mode in ('normal','sanitized'):
  cmd=['taskset','-c','0','nice','-n','19','python3',str(stage/'run_real_asn_tests.py'),'--include',str(include),'--library',str(library),'--output',str(stage/mode)]
  if mode=='sanitized':cmd.append('--sanitize')
  p=subprocess.run(cmd,capture_output=True,text=True,timeout=150)
  rec={'mode':mode,'argv':cmd,'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
  (stage/(mode+'-execution.json')).write_text(json.dumps(rec,indent=2));runs.append(rec)
  if p.returncode:break
finally:
 after=snapshot();(stage/'protected-after.json').write_text(json.dumps(after,indent=2))
 receipt={'stage':str(stage),'radio_off_checked':True,'production_mutated':False,'protected_unchanged':before==after,'protected_count':len(before),'runs':runs}
 (stage/'execution-receipt.json').write_text(json.dumps(receipt,indent=2))
print(json.dumps({'stage':str(stage),'protected_unchanged':before==after,'returns':[r['returncode'] for r in runs]}))
'''.replace("ROOT", repr(REMOTE)).replace("STAGE", repr(scratch)).replace("FILES", repr(files))
    client = connect("ue")
    local = HERE / ("execution-" + stamp)
    local.mkdir()
    try:
        _, out, err = client.exec_command(shlex.join(["sudo", "-n", "python3", "-c", code]), timeout=360)
        stdout, stderr = out.read().decode(), err.read().decode()
        status = out.channel.recv_exit_status()
        (local / "remote-execution.json").write_text(json.dumps({"returncode":status,"stdout":stdout,"stderr":stderr}, indent=2))
        if status: raise RuntimeError("Scratch execution failed; inspect local receipt")
        summary = json.loads(stdout)
        listing = "from pathlib import Path; import json; p=Path(" + repr(scratch) + "); print(json.dumps([str(x.relative_to(p)) for x in p.rglob('*') if x.is_file() and x.suffix in ('.json','.stderr','.stdout')]))"
        _, out, err = client.exec_command(shlex.join(["sudo","-n","python3","-c",listing]), timeout=20)
        names=json.loads(out.read());e=err.read()
        assert out.channel.recv_exit_status()==0
        for name in names:
            assert ".." not in Path(name).parts
            _, out, err = client.exec_command(shlex.join(["sudo","-n","cat","--",scratch+"/"+name]), timeout=30)
            data=out.read();e=err.read();assert out.channel.recv_exit_status()==0
            dest=local/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
        print(json.dumps({**summary,"local":str(local)},indent=2))
    finally:
        client.close()

if __name__ == "__main__": main()
