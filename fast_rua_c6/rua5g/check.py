"""Run an isolated, supervised check. This launcher never arms a live pick."""
import argparse, os, time, signal, subprocess, sys, threading
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument('test',choices=['verify','replay','sim','vision','observe'])
    args=p.parse_args()
    here=Path(__file__).resolve().parent
    child=subprocess.Popen(['/usr/bin/python3','-EsBu',str(here/'start.py'),'--supervised'],
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    end=threading.Event()
    lock=threading.Lock()
    def write(s):
        with lock:
            if child.poll() is None:
                try:child.stdin.write(s+'\n');child.stdin.flush()
                except (BrokenPipeError,ValueError):end.set()
    def heartbeat():
        while not end.wait(1):write('heartbeat')
    threading.Thread(target=heartbeat,daemon=True).start()
    ok=False
    try:
        for line in child.stdout:
            print(line.rstrip(),flush=True)
            if line.startswith('READY '):write(args.test)
            if line.startswith('BEGIN '):print('Log',here/'runs'/(line.split()[1]+'.log'),flush=True)
            if line.startswith(('END ','VERIFIED ','DENIED ')):
                ok=line.startswith('VERIFIED ') or (line.startswith('END ') and line.split()[2]=='0')
                if args.test=='observe':ok=ok and line.strip().endswith('observation True')
                write('exit')
    except KeyboardInterrupt:
        write('STOP')
    finally:
        end.set()
        if child.poll() is None:write('STOP')
        child.stdin.close();child.wait()
    return 0 if ok and child.returncode==0 else 1
if __name__=='__main__':sys.exit(main())
