"""Local RGB recorder. No controller connection. Single encoder per stream."""
import json
import subprocess
from collections import deque
from concurrent.futures import ThreadPoolExecutor


class Recorder:
    def __init__(self, job, name, serial):
        folder=job/'raw'
        folder.mkdir(exist_ok=True)
        self.serial=serial
        self.begin=job/'move/begin'
        self.before=deque(maxlen=12)
        self.n=0
        self.out=(folder/(name+'.jsonl')).open('x',buffering=1)
        self.proc=subprocess.Popen(['ffmpeg','-nostdin','-v','error','-xerror','-f','rawvideo',
            '-s:v','424x240','-pix_fmt','rgb24','-framerate','30','-i','pipe:0','-an','-c:v','libx264',
            '-pix_fmt','yuv420p','-preset','veryfast','-crf','14','-g','30','-bf','0','-threads','2',
            '-movflags','faststart',str(folder/(name+'.mp4'))],stdin=subprocess.PIPE)
        self.pool=ThreadPoolExecutor(1)
        self.pending=deque()

    def frame(self, a, seq, received, wall, device_ms):
        if self.proc.poll() is not None:
            raise RuntimeError('RGB encoder exited')
        data=a[::2,::2].tobytes()
        row=dict(serial=self.serial,seq=seq,received=received,wall=wall,
                 device_ms=device_ms,domain='timestamp_domain.global_time')
        self.before.append((data,row))
        if not self.begin.exists():
            return
        while self.pending and self.pending[0].done():
            self.pending.popleft().result()
        while self.before:
            rgb,record=self.before.popleft()
            self.pending.append(self.pool.submit(self.proc.stdin.write,rgb))
            self.out.write(json.dumps(dict(index=self.n,**record))+'\n')
            self.n+=1

    def close(self):
        self.pool.shutdown()
        self.out.close()
        self.proc.stdin.close()
        if self.proc.wait()!=0:
            raise RuntimeError('RGB encoding failed')
        for write in self.pending:
            write.result()
