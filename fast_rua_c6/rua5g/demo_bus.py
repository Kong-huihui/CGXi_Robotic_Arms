"""Private, lossy, machine-local display tap. No camera/network/file polling."""
import base64, ctypes as C, json, os, queue, socket, struct, threading, time
from collections import deque

MAGIC='cgxi-rua-demo-v1'
MAX=2*1024*1024
def address(side):
    return '\0%s-%s-%s'%(MAGIC,os.getuid(),side)

def same_user(sock):
    _,uid,_=struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    return uid==os.getuid()

def pictures(obj):
    # Display exactly the last pair submitted to the model. Never stream
    # prompts, tool output, authorization headers or server responses.
    found=['','']
    for msg in reversed(obj.get('messages',[])):
        if msg.get('role')!='user':continue
        items=msg.get('content')
        if not isinstance(items,list):break
        for i,item in enumerate(items):
            if not isinstance(item,dict) or item.get('type')!='image_url':continue
            tag=items[i-1].get('text','').strip().lower().strip(':') if i else ''
            if tag not in ('over_shoulder','wrist','beam'):continue
            url=item['image_url']['url']
            pre='data:image/jpeg;base64,'
            if url.startswith(pre) and len(url)<=MAX:found[int(tag=='wrist')]=url[len(pre):]
        break
    return found

def put_latest(q,x):
    try:q.put_nowait(x)
    except queue.Full:
        try:q.get_nowait()
        except queue.Empty:pass
        try:q.put_nowait(x)
        except queue.Full:pass

class Tap:
    def __init__(self,side):
        self.side=side
        self.q=queue.Queue(4)
        self.closed=False
        self.worker=threading.Thread(target=self._loop,name='display-tap',daemon=True)
        self.worker.start()
    def publish(self,event,obj=None):
        if not self.closed:put_latest(self.q,(event,obj))
    def close(self):
        self.closed=True
        put_latest(self.q,None)
    def _loop(self):
        while True:
            item=self.q.get()
            if item is None:return
            try:
                e,obj=item
                with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
                    s.settimeout(.12)
                    s.connect(address(self.side))
                    if not same_user(s):continue
                    if obj is not None:e=dict(e,frames=pictures(obj))
                    data=json.dumps(e,separators=(',',':')).encode()
                    if len(data)<MAX*2+4096:s.sendall(struct.pack('!I',len(data))+data)
            except Exception:
                pass
            finally:
                item=e=obj=None
                data=None

class _Usage(C.Structure):
    _fields_=[('gpu',C.c_uint),('memory',C.c_uint)]
class _Memory(C.Structure):
    _fields_=[('total',C.c_ulonglong),('free',C.c_ulonglong),('used',C.c_ulonglong)]

def gpu_loop(feed):
    """One NVML context per viewer. Never start a process per sample."""
    lib=None
    try:
        lib=C.CDLL('libnvidia-ml.so.1')
        if lib.nvmlInit_v2():return
        gpu=C.c_void_p()
        if lib.nvmlDeviceGetHandleByIndex_v2(0,C.byref(gpu)):return
        usage=_Usage()
        mem=_Memory()
        while not feed.done.is_set():
            if lib.nvmlDeviceGetUtilizationRates(gpu,C.byref(usage)) or lib.nvmlDeviceGetMemoryInfo(gpu,C.byref(mem)):
                feed.metrics=None
            else:
                feed.metrics=(usage.gpu,mem.used//1048576,mem.total//1048576)
            feed.done.wait(.5)
    except (AttributeError,OSError):feed.metrics=None
    finally:
        if lib:
            try:lib.nvmlShutdown()
            except Exception:pass

def exact(conn,n):
    buf=bytearray()
    while len(buf)<n:
        part=conn.recv(n-len(buf))
        if not part:raise EOFError
        buf.extend(part)
    return buf

class Feed:
    def __init__(self,side):
        self.metrics=None
        self.done=threading.Event()
        self.events=queue.Queue(18)
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:self.sock.bind(address(side))
        except OSError:
            self.sock.close()
            raise RuntimeError('此账户已有演示窗口，请回到已打开的窗口。') from None
        self.sock.listen(6)
        self.sock.settimeout(.4)
        for job in (self._receive,lambda:gpu_loop(self)):
            threading.Thread(target=job,daemon=True).start()
    def _receive(self):
        while not self.done.is_set():
            try:
                c,_=self.sock.accept()
                with c:
                    if not same_user(c):continue
                    c.settimeout(.25)
                    n=struct.unpack('!I',exact(c,4))[0]
                    if n>MAX*2+4096:continue
                    item=json.loads(exact(c,n))
                    if item.get('kind')=='input':
                        item['frames']=[base64.b64decode(x,validate=True) for x in item.get('frames',[])[:2]]
                    put_latest(self.events,item)
            except (ValueError,TypeError,AttributeError,EOFError,OSError):
                continue
    def drain(self):
        out=[]
        for _ in range(18):
            try:out.append(self.events.get_nowait())
            except queue.Empty:break
        return out
    def gpu(self):return self.metrics
    def close(self):
        self.done.set()
        self.sock.close()
