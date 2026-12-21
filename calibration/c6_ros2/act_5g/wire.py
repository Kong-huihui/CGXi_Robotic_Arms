"""A single request at a time over a mutually authenticated 5G-only stream."""
import json, ssl, socket, struct, subprocess, os
from pathlib import Path
import numpy as np

REQ=struct.Struct('!4sII7fI')  # magic, sequence, reset flag, state, first JPEG length
RESP=struct.Struct('!4sIIff')  # epoch-tag, sequence, reserved, termination head, model ms
LENGTH=struct.Struct('!I')
def route(peer,local=None,edge=False):
    cmd=['ip','-j','-4','route','get',peer]+(['from',local] if local else [])
    row=json.loads(subprocess.check_output(cmd))[0]
    dev=row['dev']
    addr=local or row.get('prefsrc','')
    if edge:
        if dev!='ogstun' or addr!='198.51.100.1': raise RuntimeError('UPF route required')
    else:
        driver=Path('/sys/class/net',dev,'device/driver').resolve().name
        if driver!='cdc_ether' or peer!='198.51.100.1' or not addr.startswith('198.51.100.'):
            raise RuntimeError(f'expected Quectel ECM to UPF, found {dev} {addr}')
        if (Path('/sys/class/net')/dev/'carrier').read_text().strip()!='1':
            raise RuntimeError('ECM carrier absent')
    return dev,addr

def context(edge):
    d=Path(os.environ.get('CGXI_TLS_DIR',Path(__file__).resolve().parent))
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if edge else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(str(d/'pair.pem'))
    ctx.load_verify_locations(cafile=str(d/'ca.pem'))
    ctx.verify_mode=ssl.CERT_REQUIRED
    if edge:ctx.num_tickets=0
    return ctx

def exact(s,n):
    data=bytearray()
    while len(data)<n:
        part=s.recv(n-len(data))
        if not part: raise EOFError('peer closed')
        data.extend(part)
    return data

def receive(s):
    n=LENGTH.unpack(exact(s,4))[0]
    if not 0<n<=240000:raise ValueError('bad message length')
    return exact(s,n)

def send(s,buf):
    s.sendall(LENGTH.pack(len(buf))+buf)
