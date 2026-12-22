"""Back up only the reviewed experiment paths on the existing GitHub branch."""
import argparse
from pathlib import Path
import re
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from remote_ops import connect, credentials

parser = argparse.ArgumentParser()
parser.add_argument('message')
parser.add_argument('files', nargs='+')
args = parser.parse_args()
remote = '/home/yuzhuo/fix_oran/hardware_migration_20261113'
destination = 'experiments/uplink_capacity_20261123'
secrets = [v[2].encode() for v in credentials().values()]
files = {}
for name in args.files:
    src = (ROOT/name).resolve()
    assert src.is_relative_to(ROOT) and src.is_file()
    assert src.suffix in {'.py','.c','.json','.md','.patch','.txt'} and 'private_snapshots' not in src.parts
    assert src.is_relative_to(HERE) or src.is_relative_to(ROOT/'evidence'), name
    content = src.read_bytes().replace(b'\r\n', b'\n')
    for secret in secrets:
        needle = re.escape(secret)
        if len(secret) < 8: needle = rb'(?<![\w])'+needle+rb'(?![\w])'
        assert not re.search(needle,content), 'Stored account credential detected'
    assert not re.search(rb'(?i)\b(?:ki|opc|op|k_amf|k_gnb)\s*[:=]\s*["\x27]?(?:0x)?[0-9a-f]{32,}',content), 'Authentication material detected'
    rel = src.relative_to(HERE if src.is_relative_to(HERE) else ROOT)
    files[f'{destination}/{rel.as_posix()}'] = content

client = connect('gnb')
try:
    git = 'git -C '+shlex.quote(remote)
    def checked(command):
        _, out, err = client.exec_command(command, timeout=90)
        result = out.read().decode().strip()
        code = out.channel.recv_exit_status()
        assert code == 0, err.read().decode()[-1500:]
        return result
    assert checked(git+' branch --show-current') == 'experiment/dpdkrf-migration-20261113'
    assert not checked(git+' diff --cached --name-only'), 'Unexpected pre-existing staged changes'
    dirs = sorted({str(Path(x).parent.as_posix()) for x in files})
    checked('cd '+shlex.quote(remote)+' && mkdir -p -- '+' '.join(map(shlex.quote,dirs)))
    with client.open_sftp() as sftp:
        for name, data in files.items():
            with sftp.open(remote+'/'+name,'wb') as target:
                target.write(data)
    checked(git+' add -- '+' '.join(map(shlex.quote,files)))
    checked(git+' diff --cached --check')
    staged = set(checked(git+' diff --cached --name-only').splitlines())
    assert staged and staged <= set(files)
    checked(git+' commit -m '+shlex.quote(args.message))
    head = checked(git+' rev-parse HEAD')
finally:
    client.close()
out = subprocess.check_output([sys.executable,'-u','-X','utf8',str(ROOT/'github_backup_via_local.py')],cwd=ROOT,text=True,encoding='utf-8')
assert any(line.startswith(head+'\trefs/heads/') for line in out.splitlines()), 'Remote Git ref did not match commit'
print('Verified GitHub commit '+head)
