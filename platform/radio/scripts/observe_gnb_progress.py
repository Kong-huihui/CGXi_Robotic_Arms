"""Bounded read-only gNB progress snapshots over one SSH connection.

Does not open a UE connection, alter radio state, or assess final throughput.
The small log-tail samples are incomplete and never replace final evidence.
"""
import argparse
import json
from pathlib import Path
import re
import shlex
import time
from remote_ops import connect


REMOTE = r'''
import json, os, re, time
from pathlib import Path
v = __VALUES__
work = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113/private') / v['case']
pid = int((work / 'radio.pid').read_text())
proc = Path('/proc') / str(pid)
expected = str(work)
start = time.monotonic()
ansi = re.compile(rb'\x1b\[[0-9;]*m')
while time.monotonic() - start < v['seconds']:
    row = {'remote_unix': time.time(), 'elapsed': time.monotonic()-start, 'pid': pid}
    try:
        assert os.readlink(proc / 'cwd') == expected, 'case cwd mismatch'
        fields = (proc / 'stat').read_text().rsplit(')', 1)[1].split()
        row.update(start_ticks=int(fields[19]), process_state=fields[0])
        with (work / 'radio.log').open('rb') as stream:
            stream.seek(0, 2)
            row['log_bytes'] = stream.tell()
            stream.seek(max(0, row['log_bytes']-65536))
            tail = ansi.sub(b'', stream.read(65536))
        row['sampled_mac_lines'] = [line.decode('ascii', 'replace') for line in tail.splitlines()
            if re.match(rb'^UE [0-9a-fA-F]+: (dlsch_rounds|ulsch_rounds)', line)][-4:]
        row['sampled_reestablishment_lines'] = [line.decode('ascii', 'replace') for line in tail.splitlines()
            if re.search(rb'(Received RRCReestablishmentComplete|Processing NR_RRCReestablishmentComplete|fallback to RRC setup)', line)][-4:]
    except (OSError, AssertionError, ValueError) as error:
        row['error'] = str(error)
    print(json.dumps(row), flush=True)
    if row.get('error'): break
    time.sleep(min(v['period'], max(0, v['seconds']-(time.monotonic()-start))))
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case')
    parser.add_argument('--seconds', type=int, default=3600)
    parser.add_argument('--period', type=int, default=60)
    args = parser.parse_args()
    assert re.fullmatch(r'[A-Za-z0-9_-]+', args.case)
    assert 60 <= args.seconds <= 3600 and 30 <= args.period <= 300
    output = Path('private_snapshots') / (args.case+'-progress.jsonl')
    assert not output.exists(), 'Do not overwrite earlier observations'
    code = REMOTE.replace('__VALUES__', repr(vars(args)))
    client = connect('gnb')
    try:
        _, stdout, stderr = client.exec_command('sudo -n taskset -c 0 nice -n 19 python3 -u -c '+shlex.quote(code), timeout=args.seconds+30)
        with output.open('x', encoding='utf-8') as stream:
            for line in stdout:
                row = json.loads(line)
                row['local_received_unix'] = time.time()
                stream.write(json.dumps(row)+'\n'); stream.flush()
                print(json.dumps(row), flush=True)
        error = stderr.read().decode('utf-8', 'replace')
        assert stdout.channel.recv_exit_status() == 0, error
    finally:
        client.close()


if __name__ == '__main__':
    main()
