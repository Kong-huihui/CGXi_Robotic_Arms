"""Independent exit observer. Can only request a stop and read status."""
from pathlib import Path
import time,json,os,select,sys,subprocess,signal
job=Path.cwd()
dry=sys.argv[1:] == ['dry']
assert dry or sys.argv[1:]==['monitor']
root=job/'dry' if dry else job
out=root/'move'
def note(k,**kw):
    print(json.dumps(dict(event=k,t=time.time(),**kw)),flush=True)
def stop(*args):
    (root/'stop.request').touch()
    note('stop requested')
def audit():
    need=(out/'begin').exists() and not (out/'halt_verified').exists()
    note('worker exited',stop_audit=need)
    if dry:
        (root/('would_stop' if need else 'would_read')).touch()
        return
    # Only if this trial started, lost its worker, and did not verify halt.
    # end_session checks the wired route, exclusive lock, no other client,
    # exact cabinet state and empty path before a single DecStop.
    if need:
        stop()
        note('recovery check',code=subprocess.run(['bash','bridge.sh',str(job),'end_session']).returncode)
    note('stationary check',code=subprocess.run(['bash','bridge.sh',str(job),'status']).returncode)
def follow():
    signal.signal(signal.SIGTERM,stop)
    if not dry:
        import sigrec
        sigrec.install(root/'observer.signal')
    (root/'observer.pid').write_text(str(os.getpid()))
    monitor=select.poll()
    launch=None
    while True:
        if (root/'cancel_observer').exists() and not (out/'begin').exists():return
        if launch is None and (root/'launcher.pid').exists() and (root/'launcher.pid').stat().st_size:
            launch=os.pidfd_open(int((root/'launcher.pid').read_text()))
            monitor.register(launch,select.POLLIN)
        if (out/'controller.pid').exists() and (out/'controller.pid').stat().st_size and launch is not None:break
        if monitor.poll(30):
            stop()
            return
    worker=os.pidfd_open(int((out/'controller.pid').read_text()))
    monitor.register(worker,select.POLLIN)
    (root/'observing').touch()
    note('observing',worker=int((out/'controller.pid').read_text()))
    while True:
        events=dict(monitor.poll())
        if worker in events:
            audit()
            break
        if launch in events:
            monitor.unregister(launch)
            note('launcher exited first')
            stop()
if __name__=='__main__':follow()
