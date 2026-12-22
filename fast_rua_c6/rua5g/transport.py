"""Fast-RUA single-turn HTTP relay on a dedicated, mutually authenticated link."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress, json, os, secrets, socket, ssl, subprocess, sys, threading, time
from pathlib import Path

HOME=Path(__file__).resolve().parent
UPF="10.45.0.1"
AIR_PORT=22727
LOCAL_PORT=18728
VLLM_PORT=18727
MODEL="fast-rua-qwen27b-dflash"
LO="127.0.0.1"
LIMIT=16*1024*1024
CALL="/v1/chat/completions"
NET=ipaddress.ip_network("10.45.0.0/16")

def route():
    rows=json.loads(subprocess.check_output(["ip","-j","-4","route","get",UPF]))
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

class Request(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.0"
    def log_message(self,*args):pass
    def handle_one_request(self):
        self.connection.settimeout(72)
        if self.server.edge:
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
        images=0
        if chat:
            try:
                j=json.loads(b)
                if j['model']!=MODEL or j.get('stream',False):raise ValueError()
                images=b.count(b'data:image/jpeg;base64,')
                if images>8:raise ValueError()
            except (ValueError,KeyError,TypeError):
                self.send_error(400);return
        c=HTTPConnection(LO if edge else UPF,VLLM_PORT if edge else AIR_PORT,timeout=70)
        error=None;received=0;status=502
        addr=self.client_address[0] if edge else self.server.ue
        try:
            if not edge:
                if route()!=(self.server.dev,addr):
                    raise ConnectionError('ECM route changed')
                sock=socket.socket()
                try:
                    pin(sock,self.server.dev)
                    sock.settimeout(5)
                    sock.bind((addr,0));sock.connect((UPF,AIR_PORT))
                    c.sock=self.server.ctx.wrap_socket(sock,server_hostname='edge.cgxi.test')
                    c.sock.settimeout(70)
                finally:sock.close()
            headers={'Connection':'close','X-RUA-Request':reqid,'Content-Type':'application/json'}
            if auth:headers['Authorization']=auth
            c.request(self.command,self.path,body=b if chat else None,headers=headers)
            res=c.getresponse()
            body=res.read(LIMIT+1)
            if len(body)>LIMIT or (res.length is not None and res.length!=0):
                raise ValueError('invalid response length')
            if res.status==200 and chat:
                data=json.loads(body)
                if not data.get('choices') or data.get('model')!=MODEL:raise ValueError('model mismatch')
            if not edge and chat and time.monotonic()-started>15:
                raise TimeoutError("decision exceeded age budget")
            received=len(body);status=res.status
        except Exception as ex:
            error=type(ex).__name__
            body=b'{"error":{"message":"RUA relay unavailable","type":"transport"}}'
        finally:c.close()
        if chat or self.path=='/v1/models':
            log('edge' if edge else 'ue',request=reqid,peer=addr,dev=self.server.dev,
                endpoint=self.path,images=images,up=size,down=received,status=status,
                elapsed_ms=round((time.monotonic()-started)*1000,2),
                body_read_ms=round((body_ready-started)*1000,2),error=error)
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Connection','close')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

class Relay(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,edge):
        self.edge=edge
        self.dev,self.ue=('ogstun',None) if edge else route()
        self.ctx=context(edge)
        super().__init__((UPF,AIR_PORT) if edge else (LO,LOCAL_PORT),Request,bind_and_activate=False)
        if edge:pin(self.socket,'ogstun')
        self.server_bind();self.server_activate()
    def verify_request(self,request,address):
        return ipaddress.ip_address(address[0]) in NET if self.edge else address[0]==LO
    def get_request(self):
        sock,addr=super().get_request()
        if self.edge:
            sock=self.ctx.wrap_socket(sock,server_side=True,do_handshake_on_connect=False)
        return sock,addr
    def handle_error(self,request,client_address):
        log('error',edge=self.edge,kind=sys.exc_info()[0].__name__)

def frontend():
    obj=Relay(False)
    threading.Thread(target=obj.serve_forever,daemon=True).start()
    return obj

if __name__=='__main__':
    if len(sys.argv)!=3 or sys.argv[1]!='--edge':raise SystemExit(2)
    owner=int(sys.argv[2])
    with Relay(True) as s:
        print('RUA_5G_EDGE_BOUND',flush=True)
        s.timeout=1
        while os.getppid()==owner:s.handle_request()
