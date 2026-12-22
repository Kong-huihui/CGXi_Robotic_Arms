"""Preserve and isolate the known HW log record interleaved into UE XER output."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import shlex
import sys
import xml.etree.ElementTree as ET

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT))
from remote_ops import connect, run

parser=argparse.ArgumentParser()
parser.add_argument('action',choices=['prepare','install','reinstall','restore'])
args=parser.parse_args()
before=(HERE/'ue_ul_guard.before.py').read_bytes()
sha=lambda b:hashlib.sha256(b).hexdigest()
assert sha(before)=='5fc6beabf5cbaa74a90a3e2ee40fdce1831a8dc83c792a0ea9226c44052daabb'
source=before.decode()
anchor=" records=[]\n for match in complete:\n  root=ET.fromstring(match[0]);assert root.tag=='CellGroupConfig'"
replacement=""" records=[]
 interleaved_hw_messages=0
 interleaved_timestamp_messages=0
 for match in complete:
  # Concurrent HW logger may split an XER token. Strip just this exact line from the parse copy.
  # Keep raw log bytes, their identity/hash, and the write-failure count in the proof.
  fragment, count = re.subn(r'\\[HW\\][ \\t]+Failed to write to RF: wrote \\d+ out of \\d+ samples\\r?\\n', '', match[0])
  interleaved_hw_messages += count
  fragment, count = re.subn(r'error: timestamp \\(\\d+\\) < slot0_timestamp \\(\\d+\\)[ \\t]*error: txaddr_offset -?\\d+, slot0_timestamp \\(\\d+\\), timestamp \\(\\d+\\)\\r?\\n', '', fragment)
  interleaved_timestamp_messages += count
  root=ET.fromstring(fragment);assert root.tag=='CellGroupConfig'"""
assert source.count(anchor)==1
source=source.replace(anchor,replacement)
anchor="'latest_reconfiguration_complete':True,"
assert source.count(anchor)==1
source=source.replace(anchor,anchor+"'interleaved_RF_write_failure_messages':interleaved_hw_messages,'interleaved_TX_timestamp_messages':interleaved_timestamp_messages,")
after=source.encode()
compile(after,'ul_mcs_table_guard.py','exec')

if args.action=='prepare':
    sample=(ROOT/'private_snapshots/recent/ulcap_ul6x3_306_20261123/ue/radio.log').read_bytes()
    orig={'__file__':str(HERE/'ue_ul_guard.before.py'),'__name__':'guard_original'}
    replacement_scope={'__file__':str(HERE/'ue_ul_guard.candidate.py'),'__name__':'guard_candidate'}
    exec(compile(before,'ul_mcs_table_guard.py','exec'),orig)
    exec(compile(after,'ul_mcs_table_guard.py','exec'),replacement_scope)
    try:
        orig['ue_rrc'](sample)
    except ET.ParseError:
        pass
    else:
        raise AssertionError('Did not reproduce the observed interleaving failure')
    proof=replacement_scope['ue_rrc'](sample)
    assert proof['state_verified'] and proof['interleaved_RF_write_failure_messages']==2
    assert proof['interleaved_TX_timestamp_messages']==2
    invalid=sample.replace(b'<firstActiveUplinkBWP-Id>0</',b'<firstActiveUplinkBWP-Id>1</')
    assert invalid!=sample
    try:
        replacement_scope['ue_rrc'](invalid)
    except AssertionError:
        pass
    else:
        raise AssertionError('Malformed/unsupported UL profile was accepted')
    diff=difflib.unified_diff(before.decode().splitlines(keepends=True),source.splitlines(keepends=True),
                             'a/scripts/ul_mcs_table_guard.py','b/scripts/ul_mcs_table_guard.py')
    (HERE/'ue-ul-xer-guard.patch').write_bytes(''.join(diff).encode())
    print(json.dumps({'before':sha(before),'candidate':sha(after),'reproduced_old_error':True,'parsed_record':proof}))
    sys.exit(0)

if args.action=='reinstall':
    restored=json.loads((HERE/'guard-xer-restore.json').read_bytes())
    assert restored=={'action':'restore','verified':True,'before':sha(after),'after':sha(before)}, 'Missing verified XER guard restoration'

r=run('gnb','for name in nr-softmodem nr-uesoftmodem iperf3; do if pgrep -x "$name" >/dev/null; then exit 3; fi; done',15)
assert r['exit']==0
base='/home/kong/fix_oran/hardware_migration_20261113'
snap=json.loads((HERE/'baseline-public.json').read_bytes())['hosts']['ue']['copy_dir']
target=base+'/scripts/ul_mcs_table_guard.py'
stage=base+'/private/ulcap_ue_guard_xer_20261123_'+sha(after)[:12]+'.py'
settings={'target':target,'backup':snap+target,'candidate':stage,'before':sha(before),'after':sha(after),'action':args.action}
code=r'''
import hashlib,json,os,subprocess
from pathlib import Path
v=VALUES
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
assert all(subprocess.run(['pgrep','-x',name],stdout=subprocess.DEVNULL).returncode==1
           for name in ('nr-softmodem','nr-uesoftmodem','iperf3')),'Active radio or throughput process'
for proc in Path('/proc').glob('[0-9]*'):
    try: argv=(proc/'cmdline').read_bytes().split(b'\0')
    except (FileNotFoundError,ProcessLookupError): continue
    assert not any(Path(os.fsdecode(arg)).name=='radio_session.py' for arg in argv if arg),'Active radio supervisor'
t=Path(v['target']);b=Path(v['backup']);c=Path(v['candidate'])
assert all(p.is_file() and not p.is_symlink() for p in (t,b,c))
assert sha(b)==v['before'] and sha(c)==v['after']
is_install=v['action'] in ('install','reinstall');old=v['before' if is_install else 'after'];new=v['after' if is_install else 'before']
assert sha(t)==old,'Unexpected live XER guard SHA-256'
st=t.stat();tmp=t.with_name(t.name+'.ulcap-xer')
with tmp.open('xb') as out:
    out.write((c if is_install else b).read_bytes());out.flush();os.fsync(out.fileno())
os.chmod(tmp,st.st_mode & 0o777);os.chown(tmp,st.st_uid,st.st_gid)
if not is_install:os.utime(tmp,ns=(b.stat().st_atime_ns,b.stat().st_mtime_ns))
os.replace(tmp,t);assert sha(t)==new
print(json.dumps({'action':v['action'],'verified':True,'before':old,'after':new}))
'''.replace('VALUES',repr(settings))

client=connect('ue')
try:
    if args.action=='install':
        with client.open_sftp() as sftp:
            with sftp.open(stage,'wxb') as dest:dest.write(after)
    _,o,e=client.exec_command('sudo -n python3 -c '+shlex.quote(code),timeout=30)
    data=o.read().decode()
    assert o.channel.recv_exit_status()==0,e.read().decode()[-1000:]
finally:
    client.close()
(HERE/f'guard-xer-{args.action}.json').write_text(data)
print(data.strip())
