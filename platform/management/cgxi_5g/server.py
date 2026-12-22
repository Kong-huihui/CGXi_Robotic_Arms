import argparse, json, socket, time, signal, traceback
from pathlib import Path
import numpy as np
import cv2
import av
import torch
from edge_model import EdgeModel,MODEL_SHA256,HEAD_SHA256
from wire import route,context,REQ,RESP,send,receive

def decode(b):
    a=cv2.imdecode(np.frombuffer(b,dtype=np.uint8),cv2.IMREAD_COLOR)
    if a is None or a.shape!=(144,256,3):raise ValueError('invalid JPEG')
    return cv2.cvtColor(a,cv2.COLOR_BGR2RGB)

def session(sock,m,until):
    m.reset()
    send(sock,b'C6-ACT-109-v1')
    ix=0
    decoder=None
    while time.monotonic()<until:
        try:buf=receive(sock)
        except EOFError:break
        tag,n,reset,*fields=REQ.unpack_from(buf)
        split=REQ.size+fields[-1]
        if ix!=n or reset not in (0,1) or (not ix and not reset) or not REQ.size<split<=len(buf):
            raise ValueError('bad request header')
        if reset:m.reset()
        if tag==b'V609' and split==len(buf):
            if decoder is None:
                decoder=av.CodecContext.create('h264','r')
                decoder.thread_count=1
                decoder.open()
            frames=decoder.decode(av.Packet(bytes(buf[REQ.size:])))
            if len(frames)!=1 or frames[0].is_corrupt or (frames[0].width,frames[0].height)!=(256,288):
                raise ValueError('invalid video pair')
            rgb=frames[0].to_ndarray(format='rgb24')
            a,b=rgb[:144],rgb[144:]
        elif tag==b'C609' and split<len(buf) and decoder is None:
            a,b=decode(buf[REQ.size:split]),decode(buf[split:])
        else:raise ValueError('invalid codec')
        r=m.predict(fields[:7],a,b)
        values=np.asarray(r['actions']+[r['action']],dtype='>f4')
        send(sock,RESP.pack(b'A109',ix,0,r['remaining'],r['latency_ms'])+values.tobytes())
        if ix%100==0:print(json.dumps(dict(seq=ix,model_ms=r['latency_ms'],codec=tag.decode(),image_bytes=len(buf)-REQ.size)),flush=True)
        ix+=1
    print('CLOSED',ix,flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--peer',required=True)
    p.add_argument('--port',type=int,default=22709)
    p.add_argument('--seconds',type=int,default=1800)
    args=p.parse_args()
    local='10.45.0.1'
    dev,_=route(args.peer,local,True)
    ctx=context(True)
    torch.set_num_threads(2)
    cv2.setNumThreads(1)
    m=EdgeModel('model','end109.safetensors')
    dummy=np.zeros((144,256,3),np.uint8)
    for _ in range(12):m.predict([0.]*7,dummy,dummy)
    m.reset()
    with socket.socket() as srv:
        srv.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        srv.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,dev.encode()+b'\0')
        srv.bind((local,args.port))
        srv.listen(3)
        srv.settimeout(1)
        until=time.monotonic()+args.seconds
        print('READY',dev,local,args.peer,torch.cuda.get_device_name(),MODEL_SHA256,HEAD_SHA256,flush=True)
        while time.monotonic()<until:
            try:raw,addr=srv.accept()
            except socket.timeout:continue
            with raw:
                if addr[0]!=args.peer:continue
                raw.settimeout(8)
                raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                try:
                    with ctx.wrap_socket(raw,server_side=True) as sock:
                        print('ACCEPT',addr,sock.version(),flush=True)
                        session(sock,m,until)
                except Exception:traceback.print_exc()
                finally:m.reset()

if __name__=='__main__':main()
