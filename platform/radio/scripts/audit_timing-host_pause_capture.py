"""Start before RF: keep a dedicated SSH exec open and save bounded observer output.

python audit_timing/host_pause_capture.py SESSION --seconds 120 --wait-seconds 90
Does not start or stop radio. All observations saved locally, never echoed.
"""
import argparse
import json
from pathlib import Path
import re
import shlex
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from remote_ops import connect


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('session')
    parser.add_argument('--seconds', type=int, default=120)
    parser.add_argument('--wait-seconds', type=int, default=90)
    parser.add_argument('--interval-ms', type=int, default=10)
    parser.add_argument('--no-stdio-locks', action='store_true')
    args = parser.parse_args()
    assert re.fullmatch(r'[A-Za-z0-9_-]+', args.session)
    root = Path(__file__).resolve().parents[1]
    output = root / 'private_snapshots' / ('host-pause-' + args.session + '.jsonl')
    assert not output.exists(), 'Choose a new session; output already exists'
    output.parent.mkdir(exist_ok=True)
    client = connect('gnb')
    errors = []
    try:
        client.get_transport().set_keepalive(10)
        argv = ['sudo', '-n', 'python3', '-u', '-', args.session,
                '--seconds', str(args.seconds), '--wait-seconds', str(args.wait_seconds),
                '--interval-ms', str(args.interval_ms)]
        if args.no_stdio_locks:
            argv.append('--no-stdio-locks')
        incoming, outgoing, stderr = client.exec_command(' '.join(shlex.quote(x) for x in argv),
                                                       timeout=args.wait_seconds + args.seconds + 60)
        def drain_errors():
            errors.append(stderr.read().decode('utf-8', errors='replace'))
        drain = threading.Thread(target=drain_errors, daemon=True)
        drain.start()
        incoming.write(Path(__file__).with_name('host_pause_observer.py').read_text(encoding='utf-8'))
        incoming.flush()
        incoming.channel.shutdown_write()
        with output.open('x', encoding='utf-8', newline='\n') as target:
            first = outgoing.readline()
            if not first:
                raise RuntimeError('Observer did not reach readiness')
            value = json.loads(first)
            assert value['type'] == 'ready_wait', value
            target.write(first)
            target.flush()
            print(json.dumps({'ready': True, 'session': args.session, 'output': str(output),
                              'observer_cpus': value['observer_cpus'], 'observer_nice': value['observer_nice']}), flush=True)
            for line in outgoing:
                target.write(line)
        code = outgoing.channel.recv_exit_status()
        drain.join(timeout=5)
        if ''.join(errors):
            output.with_suffix('.stderr.txt').write_text(''.join(errors), encoding='utf-8')
        print(json.dumps({'complete': code == 0, 'exit': code, 'output': str(output),
                          'bytes': output.stat().st_size}), flush=True)
        if code:
            raise SystemExit(code)
    finally:
        client.close()


if __name__ == '__main__':
    main()
