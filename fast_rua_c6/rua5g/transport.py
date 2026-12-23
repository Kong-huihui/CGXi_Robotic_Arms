"""Fast-RUA single-turn HTTP relay on a dedicated, mutually authenticated link."""
from http.client import HTTPConnection
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress, json, os, re, secrets, socket, ssl, subprocess, sys, threading, time
import zlib
import air_body
from pathlib import Path

HOME=Path(__file__).resolve().parent
UPF="10.45.0.1"
AIR_PORT=22727
LOCAL_PORT=18728
VLLM_PORT=18727
SSH_LOCAL=18729
SSH_EDGE=22728
MODEL="fast-rua-qwen27b-dflash"
LO="127.0.0.1"
LIMIT=16*1024*1024
CALL="/v1/chat/completions"
BACKEND_HEADER="X-RUA-Backend-Ms"
CHAT_SECONDS=15
PROBE_SECONDS=2.5
NET=ipaddress.ip_network("10.45.0.0/16")

def wifi_route():
    routes=json.loads(subprocess.check_output(['ip','-j','-4','route','show','default'],timeout=1))
    row=min(routes,key=lambda r:r.get('metric',0),default={})
    dev=row.get('dev','')
    if not (dev.startswith('wl') and (Path('/sys/class/net')/dev/'wireless').exists()
            and row.get('prefsrc')):
        raise RuntimeError('Wi-Fi 默认路由未就绪，请检查无线网络。')
    return dev,row['prefsrc']

def route():
    rows=json.loads(subprocess.check_output(["ip","-j","-4","route","get",UPF],timeout=1))
    dev=rows[0]["dev"]
    addr=rows[0].get("prefsrc","")
    if not dev.startswith(("enx","usb")) or "gateway" in rows[0]:
        raise RuntimeError("No direct 5G ECM route to UPF")
    if ipaddress.ip_address(addr) not in NET or addr==UPF:
        raise RuntimeError("Missing 5G UE address")
    driver=(Path('/sys/class/net')/dev/'device/driver').resolve().name
    if driver not in ("cdc_ether","cdc_ncm","qmi_wwan"):
        raise RuntimeError("5G USB driver did not match")
    return dev,addr

def pin(sock,dev):
    sock.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,dev.encode()+b'\0')

def context(edge):
    purpose=ssl.Purpose.CLIENT_AUTH if edge else ssl.Purpose.SERVER_AUTH
    ctx=ssl.create_default_context(purpose,cafile=str(HOME/'ca.pem'))
    ctx.minimum_version=ssl.TLSVersion.TLSv1_3
    ctx.verify_mode=ssl.CERT_REQUIRED
    ctx.load_cert_chain(str(HOME/'pair.pem'))
    return ctx

def log(side,**values):
    d=HOME/'runs';d.mkdir(exist_ok=True,mode=0o700)
    with (d/(side+'.jsonl')).open('a',encoding='utf8') as f:
        f.write(json.dumps(dict(ts=time.time(),**values),separators=(',',':'))+'\n')

def ms(start):
    return round((time.monotonic()-start)*1000,3)

PHASE_TEXT={
    'queue':'排队','route':'路由检查','connect':'连接','encode':'图像编码',
    'write':'发送请求','wait_response':'等待响应','read':'读取响应',
    'validate':'响应校验','transport':'通信',
}

@contextmanager
def timed_phase(info,name):
    info['phase']=name
    started=time.monotonic()
    try:yield
    finally:info[name+'_ms']=ms(started)

def failure_body(info,source,timeout):
    # Never put exception strings, headers, raw gateway responses or user input
    # in the UI. Only locally defined labels are used on this path.
    phase=info.get('phase','transport')
    if phase not in PHASE_TEXT:phase='transport'
    code='rua_'+phase+('_timeout' if timeout else '_failed')
    label={'5g':'5G','ssh':'Wi-Fi SSH','edge':'边端模型服务'}[source]
    message=label+' '+PHASE_TEXT[phase]+('超时' if timeout else '失败')
    info.update(phase=phase,error_code=code,error_source=source)
    return json.dumps({'error':dict(type='transport',code=code,phase=phase,
                       source=source,message=message)},ensure_ascii=False).encode()

def edge_failure(info,body):
    # An older relay or the backend may return an unstructured 502.
    info['phase']='transport'
    try:
        err=json.loads(body)['error']
        phase=err['phase']
        if phase in PHASE_TEXT and err['code'] in ('rua_'+phase+'_failed','rua_'+phase+'_timeout'):
            info['phase']=phase
            return failure_body(info,'edge',err['code'].endswith('_timeout'))
    except (ValueError,KeyError,TypeError,RecursionError):pass
    return failure_body(info,'edge',False)

def record_timing(info,raw):
    # Compare durations, not wall clocks. This residual includes both relay
    # overhead and network transit, excluding local routing and image encoding.
    if not isinstance(raw,str) or not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,3})?',raw):
        return
    backend=float(raw)
    exchange=round(info['write_ms']+info['wait_response_ms']+info['read_ms'],3)
    if not 0<backend<=exchange:return
    info.update(backend_ms=backend,
                communication_ms=round(info.get('connect_ms',0)+exchange-backend,3))

def read_reply(c,method,path,payload,headers,reqid=None,info=None,require_match=True):
    if info is None:info={}
    # request() finishes once the local socket accepts the bytes. They may
    # still be in transit during getresponse(). Compare edge body_read_ms.
    with timed_phase(info,'write'):
        c.request(method,path,body=payload,headers=headers)
    with timed_phase(info,'wait_response'):
        res=c.getresponse()
    with timed_phase(info,'read'):
        body=res.read(LIMIT+1)
        if len(body)>LIMIT or (res.length is not None and res.length!=0):
            raise ValueError('invalid response length')
    if reqid:
        if res.getheader('X-RUA-Request')!=reqid:
            if require_match:
                info['phase']='validate'
                raise ValueError('unmatched response')
        elif method=='POST' and res.status==200:
            record_timing(info,res.getheader(BACKEND_HEADER))
    return res.status,body

class AirConnection(HTTPConnection):
    """Pin every new TCP connection, including HTTPConnection reconnects."""
    def __init__(self,server):
        super().__init__(UPF,AIR_PORT,timeout=70)
        self.server=server
        self.prior=set()
        self.last=0.
        self.deadline=0.
    def remaining(self):
        left=self.deadline-time.monotonic()
        if left<=0:raise TimeoutError("RUA request expired")
        return left
    def connect(self):
        self.prior.clear()
        sock=socket.socket()
        try:
            ssh=getattr(self.server,'mode','5g')=='ssh'
            if not ssh:pin(sock,self.server.dev)
            sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            sock.settimeout(min(5,self.remaining()))
            sock.bind((LO if ssh else self.server.ue,0))
            sock.connect((LO,SSH_LOCAL) if ssh else (UPF,AIR_PORT))
            sock.settimeout(min(5,self.remaining()))
            self.sock=self.server.ctx.wrap_socket(sock,server_hostname='edge.cgxi.test')
        finally:sock.close()

@contextmanager
def bounded_io(c):
    # Keep slow trickle reads from extending the deadline. Join the timer
    # before releasing the lock so it can never touch the next request.
    sock=c.sock
    sock.settimeout(c.remaining())
    def expire():
        try:sock.shutdown(socket.SHUT_RDWR)
        except OSError:pass
    timer=threading.Timer(c.remaining(),expire)
    timer.daemon=True
    timer.start()
    try:
        try:yield
        except Exception as ex:
            # Our deadline shutdown can surface as RemoteDisconnected,
            # truncated content, or an SSL error instead of socket.timeout.
            if time.monotonic()>=c.deadline and not isinstance(ex,TimeoutError):
                raise TimeoutError("RUA request expired") from ex
            raise
        c.remaining()
    finally:
        timer.cancel()
        timer.join()

class AirLink:
    def __init__(self,server,optimized):
        self.server=server
        self.optimized=optimized
        self.lock=threading.Lock()
        self.conn=AirConnection(server)
        self.closed=threading.Event()
    def close(self):
        self.closed.set()
        if self.lock.acquire(blocking=False):
            try:self.conn.close()
            finally:self.lock.release()
    def call(self,method,path,b,headers,info,started):
        chat=method=='POST'
        deadline=started+(CHAT_SECONDS if chat else PROBE_SECONDS)
        info['phase']='queue'
        if not self.lock.acquire(timeout=max(0,deadline-time.monotonic()) if chat else 0):
            raise TimeoutError("RUA link busy")
        try:
            c=self.conn
            try:
                if self.closed.is_set():raise ConnectionError('closed link')
                c.deadline=deadline
                c.remaining()
                info['phase']='route'
                ssh=getattr(self.server,'mode','5g')=='ssh'
                if (wifi_route() if ssh else route())!=(self.server.dev,self.server.ue):
                    raise ConnectionError('Selected route changed')
                if not self.optimized or time.monotonic()-c.last>40:
                    c.close()
                info['reused']=c.sock is not None
                if not c.sock:
                    with timed_phase(info,'connect'):c.connect()
                pending=None
                if self.optimized:
                    headers['Connection']='keep-alive'
                    headers['X-RUA-Link']='1'
                    if b is not None and not ssh:
                        info['phase']='encode'
                        t=time.monotonic()
                        try:compact,pending,hits=air_body.pack(b,c.prior)
                        except ValueError:
                            # Free text may contain a literal data-URL prefix.
                            # Forward the original valid JSON unchanged.
                            compact,pending,hits=b,set(),0
                        if len(compact)<len(b):
                            b=compact
                            headers['Content-Encoding']=air_body.CODEC
                            info.update(wire_up=len(b),hits=hits)
                        else:pending=set()
                        info['encode_ms']=ms(t)
                if b is not None:
                    notify_viewer(self.server,'input',request=headers['X-RUA-Request'],
                                  up=info.get('original',len(b)),**info)
                with bounded_io(c):
                    code,body=read_reply(c,method,path,b,headers,
                        headers['X-RUA-Request'],info,self.optimized)
                if self.closed.is_set():raise ConnectionError('closed link')
                if not self.optimized or code!=200:
                    c.close()
                elif pending is not None:
                    c.prior=pending
                c.last=time.monotonic()
                return code,body
            except Exception:
                # Never silently retry or fall back to SSH. A new connection
                # starts with no image references on either endpoint.
                c.close()
                raise
        finally:
            self.lock.release()
            if self.closed.is_set():self.close()

def notify_viewer(server,kind,obj=None,**kw):
    tap=getattr(server,'tap',None)
    if tap:
        try:
            tap.publish(dict(kind=kind,mode=server.mode,session=server.session,
                             iface=server.dev,at=time.monotonic(),**kw),obj)
        except Exception:pass

class Request(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(self,*args):pass
    def handle_one_request(self):
        self.connection.settimeout(72)
        if self.server.edge and not hasattr(self,'frames'):
            self.frames={}
            self.connection.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            self.connection.settimeout(5)
            self.connection.do_handshake()
            self.connection.settimeout(72)
        super().handle_one_request()
    def do_GET(self):self.relay()
    def do_POST(self):self.relay()
    def relay(self):
        edge=self.server.edge
        started=time.monotonic()
        reqid=self.headers.get('X-RUA-Request','') if edge else secrets.token_hex(12)
        if len(reqid)!=24 or not all(c in '0123456789abcdef' for c in reqid):
            self.send_error(400);return
        chat=self.command=='POST' and self.path==CALL
        if not (chat or self.command=='GET' and self.path in ('/health','/v1/models')):
            self.send_error(404);return
        if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length',[]))>1:
            self.send_error(400);return
        h=self.headers.get('Content-Length','0')
        if not h.isdigit() or len(h)>9 or int(h)>LIMIT or (not chat and int(h)):
            self.send_error(413);return
        size=int(h)
        auth=self.headers.get('Authorization','')
        if chat and not auth.startswith("Bearer "):
            self.send_error(401);return
        b=self.rfile.read(size)
        body_ready=time.monotonic()
        if len(b)!=size:self.send_error(400);return
        info=dict(wire_up=size,hits=0)
        keep=edge and self.headers.get('X-RUA-Link')=='1' and not self.close_connection
        coding=self.headers.get('Content-Encoding','')
        if coding:
            if not (keep and chat and coding==air_body.CODEC):
                self.send_error(415);return
            try:
                t=time.monotonic()
                b,self.frames,hits=air_body.unpack(b,self.frames)
                size=len(b)
                info.update(hits=hits,restore_ms=ms(t))
            except (ValueError,zlib.error):
                self.send_error(400);return
        elif edge and chat:self.frames={}
        images=0
        if chat:
            try:
                j=json.loads(b)
                if j['model']!=MODEL or j.get('stream',False):raise ValueError()
                images=b.count(b'data:image/jpeg;base64,')
                if images>8:raise ValueError()
            except (ValueError,KeyError,TypeError,AttributeError):
                self.send_error(400);return
        error=None;received=0;status=502
        read_ms=round((body_ready-started)*1000,2)
        if chat and edge:
            notify_viewer(self.server,'input',j,request=reqid,up=size,
                          images=images,body_read_ms=read_ms,**info)
        addr=self.client_address[0] if edge else self.server.ue
        try:
            headers={'Connection':'close','X-RUA-Request':reqid,'Content-Type':'application/json'}
            if auth:headers['Authorization']=auth
            payload=b if chat else None
            if edge:
                c=HTTPConnection(LO,VLLM_PORT,timeout=70)
                t=time.monotonic()
                try:
                    with timed_phase(info,'connect'):c.connect()
                    code,body=read_reply(c,self.command,self.path,payload,headers,None,info)
                finally:c.close()
                info['backend_ms']=ms(t)
            else:
                if chat:info['original']=size
                code,body=self.server.air.call(self.command,self.path,payload,headers,info,started)
            info['phase']='validate'
            if code==200 and chat:
                data=json.loads(body)
                if not data.get('choices') or data.get('model')!=MODEL:raise ValueError('model mismatch')
            if not edge and chat and time.monotonic()-started>CHAT_SECONDS:
                raise TimeoutError("decision exceeded age budget")
            received=len(body);status=code
            if code==502:
                if edge:
                    info['phase']='transport'
                    body=failure_body(info,'edge',False)
                else:body=edge_failure(info,body)
            else:info.pop('phase',None)
        except Exception as ex:
            error=type(ex).__name__
            source='edge' if edge else getattr(self.server,'mode','5g')
            body=failure_body(info,source,isinstance(ex,TimeoutError))
        info.pop('original',None)
        if chat and not edge and (status!=200 or 'backend_ms' not in info):
            info.update(backend_ms=None,communication_ms=None)
        duration=round((time.monotonic()-started)*1000,2)
        if chat or self.path=='/v1/models':
            notify_viewer(self.server,'result' if chat else 'health',request=reqid,
                images=images,up=size,down=received,status=status,elapsed_ms=duration,
                body_read_ms=read_ms,**info)
            log('edge' if edge else 'ue',request=reqid,peer=addr,dev=self.server.dev,
                mode=getattr(self.server,'mode','5g'),endpoint=self.path,images=images,
                up=size,down=received,status=status,elapsed_ms=duration,
                body_read_ms=read_ms,error=error,**info)
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        if edge and chat and status==200:
            self.send_header(BACKEND_HEADER,format(info['backend_ms'],'.3f'))
        if not edge and self.path=='/v1/models':
            # Local health only. A 502 can originate at either end of the link.
            stage='edge' if not error else ('timeout' if error=='TimeoutError' else 'transport')
            self.send_header('X-RUA-Probe',stage)
        self.send_header('X-RUA-Request',reqid)
        self.send_header('Connection','keep-alive' if keep and status==200 else 'close')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

class Relay(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,edge,*,optimized=True,port=LOCAL_PORT,mode='5g',monitor=False):
        if mode not in ('5g','ssh'):raise ValueError('invalid link')
        self.mode=mode
        self.session=secrets.token_hex(8)
        self.tap=None
        self.edge=edge
        if edge:self.dev,self.ue=('ogstun' if mode=='5g' else 'SSH'),None
        else:self.dev,self.ue=route() if mode=='5g' else wifi_route()
        self.ctx=context(edge)
        self.air=None if edge else AirLink(self,optimized)
        bind=(UPF,AIR_PORT) if mode=='5g' else (LO,SSH_EDGE)
        super().__init__(bind if edge else (LO,port),Request,bind_and_activate=False)
        try:
            if edge and mode=='5g':pin(self.socket,'ogstun')
            self.server_bind();self.server_activate()
            if monitor:
                from demo_bus import Tap
                self.tap=Tap('edge' if edge else 'ue')
        except BaseException:
            self.server_close()
            raise
    def server_close(self):
        if self.tap:self.tap.close()
        if self.air:self.air.close()
        super().server_close()
    def verify_request(self,request,address):
        return ipaddress.ip_address(address[0]) in NET if self.edge and self.mode=='5g' else address[0]==LO
    def get_request(self):
        sock,addr=super().get_request()
        if self.edge:
            sock=self.ctx.wrap_socket(sock,server_side=True,do_handshake_on_connect=False)
        return sock,addr
    def handle_error(self,request,client_address):
        log('error',edge=self.edge,kind=sys.exc_info()[0].__name__)

def frontend(*,optimized=True,port=LOCAL_PORT,mode='5g',monitor=False):
    obj=Relay(False,optimized=optimized,port=port,mode=mode,monitor=monitor)
    threading.Thread(target=obj.serve_forever,kwargs={'poll_interval':.075},daemon=True).start()
    return obj

if __name__=='__main__':
    if len(sys.argv)!=3 or sys.argv[1]!='--edge':raise SystemExit(2)
    owner=int(sys.argv[2])
    with Relay(True) as s:
        print('RUA_5G_EDGE_BOUND',flush=True)
        s.timeout=1
        while os.getppid()==owner:s.handle_request()
