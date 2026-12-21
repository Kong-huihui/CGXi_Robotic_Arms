"""UE. No model, no SDK and no fallback over the management network."""
import os, time, socket
import cv2
import numpy as np
from wire import route,context,REQ,RESP,send,receive

class Client:
    def __init__(self,host='198.51.100.1',bind=None,port=22709,quality=75):
        self.dev,self.bind=route(host,bind)
        self.peer=(host,port)
        self.quality=int(quality)
        self.codec=os.environ.get("CGXI_CODEC","jpeg")
        if self.codec not in ("jpeg","h264rgb"):raise ValueError('bad codec')
        self.crf=int(os.environ.get("CGXI_CRF","16"))
        if not 0<=self.crf<=35:raise ValueError('bad CRF')
        self.enc=None
        if not 1<=self.quality<=100:raise ValueError('JPEG quality')
        self.seq=0
        self.reset_next=True
        self.sock=None

    def __enter__(self):
        ctx=context(False)
        raw=socket.socket()
        try:
            raw.settimeout(5)
            raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            raw.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,self.dev.encode()+b'\0')
            raw.bind((self.bind,0))
            raw.connect(self.peer)
            self.sock=ctx.wrap_socket(raw,server_hostname='edge.cgxi.test')
            if receive(self.sock)!=b'C6-ACT-109-v1':raise ValueError('protocol mismatch')
            self.sock.settimeout(2)
            return self
        except BaseException:
            raw.close()
            self.close()
            raise

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock=None

    def __exit__(self,*_):self.close()
    def reset(self):self.reset_next=True

    def encode(self,rgb):
        if rgb.shape!=(240,424,3) or rgb.dtype!=np.uint8:raise ValueError('bad camera frame')
        a=cv2.resize(rgb,(256,144),interpolation=cv2.INTER_AREA)
        ok,j=cv2.imencode('.jpg',cv2.cvtColor(a,cv2.COLOR_RGB2BGR),[cv2.IMWRITE_JPEG_QUALITY,self.quality])
        if not ok:raise ValueError('jpeg encode failed')
        return j.tobytes()

    def video_pair(self,beam,wrist):
        import av
        if self.enc is None:
            self.enc=av.CodecContext.create("libx264rgb","w")
            self.enc.width,self.enc.height=256,288
            self.enc.pix_fmt="rgb24"
            from fractions import Fraction
            self.enc.time_base=Fraction(1,20)
            self.enc.thread_count=1
            self.enc.options={"preset":"veryfast","tune":"zerolatency","crf":str(self.crf),
                "x264-params":"keyint=1200:scenecut=0:bframes=0:rc-lookahead=0:ref=1"}
            self.enc.open()
        if any(z.shape!=(240,424,3) or z.dtype!=np.uint8 for z in (beam,wrist)):
            raise ValueError("bad camera pair")
        rgb=np.vstack([cv2.resize(z,(256,144),interpolation=cv2.INTER_AREA) for z in (beam,wrist)])
        fr=av.VideoFrame.from_ndarray(rgb,format="rgb24")
        fr.pts=self.seq
        packets=self.enc.encode(fr)
        if len(packets)!=1 or packets[0].pts!=self.seq:raise ValueError("delayed encoder")
        return bytes(packets[0])

    def predict(self,state,beam,wrist):
        start=time.monotonic()
        if len(state)!=7 or not np.isfinite(state).all():raise ValueError('invalid state')
        if self.codec=="h264rgb":
            a,b=self.video_pair(beam,wrist),b''
            tag=b'V609'
        else:
            a,b=self.encode(beam),self.encode(wrist)
            tag=b'C609'
        blob=REQ.pack(tag,self.seq,int(self.reset_next),*state,len(a))+a+b
        sent=time.monotonic()
        try:
            send(self.sock,blob)
            reply=receive(self.sock)
            received=time.monotonic()
            magic,n,flags,remaining,ms=RESP.unpack_from(reply)
            vals=np.frombuffer(reply,dtype='>f4',offset=RESP.size)
            if ((magic,n,flags)!=(b'A109',self.seq,0) or vals.size!=287 or
                    not np.isfinite(vals).all() or not np.isfinite([remaining,ms]).all()):
                raise ValueError('invalid response')
            if self.reset_next and not np.array_equal(vals[:7],vals[-7:]):
                raise ValueError('stale ensemble')
            result=dict(epoch=109,seq=n,actions=vals[:280].reshape(40,7).tolist(),
                        action=vals[280:].tolist(),remaining=remaining,latency_ms=ms,
                        codec=self.codec,crf=self.crf if self.codec=='h264rgb' else None,
                        image_bytes=len(a)+len(b),encode_ms=(sent-start)*1e3,
                        rtt_ms=(received-sent)*1e3,total_ms=(time.monotonic()-start)*1e3)
            self.seq+=1
            self.reset_next=False
            return result
        except BaseException:
            self.close()
            raise
