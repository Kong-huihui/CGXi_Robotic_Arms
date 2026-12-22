"""Read-only bounded capture of OAI -q stats for one owned gNB session.

python3 collect_l1_timing.py SESSION --seconds 180 > PRIVATE_OUTPUT.jsonl
Does not control RF or write files itself. Start after radio.pid exists.
The printed mean is cumulative; interval_mean_us derives differences of totals.
The printed max periodically resets and must not be called a lifetime maximum.
"""
import argparse
import json
from pathlib import Path
import re
import time

p = argparse.ArgumentParser()
p.add_argument('session')
p.add_argument('--seconds', type=int, default=180)
a = p.parse_args()
assert re.fullmatch('[A-Za-z0-9_-]+', a.session) and 1 <= a.seconds <= 7200
work = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113/private')/a.session
pid = int((work/'radio.pid').read_text())
proc = Path('/proc')/str(pid)
assert (proc/'exe').resolve().name == 'nr-softmodem'
assert (proc/'cwd').resolve() == work.resolve()
started_ticks = (proc/'stat').read_text().rsplit(')', 1)[1].split()[19]
pattern = re.compile(r'^\s*(.+?):\s*([0-9.]+) us;\s*([0-9]+);\s*([0-9.]+) us;\s*$', re.M)
previous = {}
start = time.monotonic()
previous_mtime = None
print(json.dumps({'session': a.session, 'pid': pid, 'sampling_seconds': 1,
                  'format': 'name: cumulative_mean_us; cumulative_trials; periodically_reset_max_us',
                  'note': 'L1 Tx job is serial service time including child waits, not FIFO waiting. mu1 slot=500us. Max resets each16384 trials; it is not a lifetime maximum. Concurrent readers/writers are unsynchronized.'}), flush=True)
while time.monotonic()-start < a.seconds:
    try:
        if (proc/'stat').read_text().rsplit(')', 1)[1].split()[19] != started_ticks:
            break
        file = work/'nrL1_stats.log'
        mtime = file.stat().st_mtime_ns
        text = file.read_text(errors='replace')
    except (FileNotFoundError, ProcessLookupError):
        break
    if mtime != previous_mtime:
        metrics = {}
        for name, mean, count, maximum in pattern.findall(text):
            mean, count, maximum = float(mean), int(count), float(maximum)
            metric = {'cumulative_mean_us': mean, 'trials': count, 'recent_max_us': maximum}
            old = previous.get(name)
            if old and count > old[1]:
                interval_mean = (mean*count-old[0]*old[1])/(count-old[1])
                if interval_mean >= 0:
                    metric.update(interval_trials=count-old[1], interval_mean_us=interval_mean)
            metrics[name] = metric
            previous[name] = (mean, count)
        if metrics:
            print(json.dumps({'elapsed': time.monotonic()-start, 'wall_unix': time.time(),
                              'file_mtime_ns': mtime, 'metrics': metrics}), flush=True)
            previous_mtime = mtime
    time.sleep(1)
