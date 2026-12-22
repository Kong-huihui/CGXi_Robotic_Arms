"""SSH runner. Credentials stay in the existing, untracked local text file."""
import argparse
import concurrent.futures
import json
from pathlib import Path
import re
import sys
import paramiko

ROOT = Path(__file__).resolve().parent
HOSTS = ('gnb', 'ue', 'vendor_gnb', 'vendor_ue')

def _entries():
    rows = []
    for line in (ROOT / 'ssh账户密码.txt').read_text(encoding='utf-8-sig').splitlines():
        login = re.search(r'ssh\s+(?:-p\s+(\d+)\s+)?([\w.-]+)@([\d.]+)', line)
        password = re.search(r'密码\s*[:：=]?\s*(.+)', line)
        if login and password:
            rows.append((login[2], login[3], password[1].strip(), int(login[1] or 22)))
    if len(rows) != 4:
        raise RuntimeError('Expected four credential entries')
    return dict(zip(HOSTS, rows))

def credentials():
    return {role: entry[:3] for role, entry in _entries().items()}

def connect(role):
    user, host, password, port = _entries()[role]
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    known = ROOT / ('.ssh_known_hosts_' + role)
    if known.exists():
        client.load_host_keys(str(known))
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(host, port=port, username=user, password=password, timeout=12,
                   auth_timeout=15, banner_timeout=15, look_for_keys=False, allow_agent=False)
    client.save_host_keys(str(known))
    return client

def run(role, command, timeout=60):
    client = None
    try:
        client = connect(role)
        _, stdout, stderr = client.exec_command(command, timeout=timeout)
        out = stdout.read().decode('utf-8', errors='replace')
        err = stderr.read().decode('utf-8', errors='replace')
        code = stdout.channel.recv_exit_status()
        for _, _, secret in credentials().values():
            pattern = re.escape(secret) if len(secret) >= 6 else r'(?<![\w])' + re.escape(secret) + r'(?![\w])'
            out, err = re.sub(pattern, '[REDACTED]', out), re.sub(pattern, '[REDACTED]', err)
        return {'host': role, 'exit': code, 'stdout': out, 'stderr': err}
    except Exception as exc:
        return {'host': role, 'error': type(exc).__name__ + ': ' + str(exc)}
    finally:
        if client:
            client.close()

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser()
    parser.add_argument('host', choices=(*HOSTS, 'all'))
    parser.add_argument('--command')
    parser.add_argument('--file')
    parser.add_argument('--timeout', type=int, default=60)
    args = parser.parse_args()
    command = Path(args.file).read_text(encoding='utf-8') if args.file else args.command
    if not command:
        parser.error('Provide --command or --file')
    roles = HOSTS if args.host == 'all' else (args.host,)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(lambda role: run(role, command, args.timeout), roles):
            logs = ROOT / 'private_snapshots'
            logs.mkdir(exist_ok=True)
            import time
            (logs / (str(time.time_ns()) + '_' + result['host'] + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            print('HOST:', result['host'], 'EXIT:', result.get('exit', 'ERROR'))
            print(result.get('stdout', ''))
            print(result.get('stderr', result.get('error', '')))
