"""Lossless, bounded framing for a single authenticated RUA session.

Only the previous accepted request on this TLS connection may supply a
reference. A new connection always sends every image. No model outputs,
task decisions, or bearer tokens are cached.
"""
import base64
import hashlib
import struct
import zlib

LIMIT=16*1024*1024
TAG=b"data:image/jpeg;base64,"
CODEC="rua-jpg-1"
UINT=struct.Struct("!I")


def take_parts(body):
    # Only replace canonical base64 tails in valid JSON. Embedded literal
    # NUL is illegal in JSON so it is an unambiguous template separator.
    if len(body)>LIMIT or b'\0' in body:
        raise ValueError("invalid request")
    template=[]
    values=[]
    off=0
    while (start:=body.find(TAG,off))>=0:
        start+=len(TAG)
        end=body.index(b'"',start)
        blob=body[start:end]
        if not blob or len(values)>=8:
            raise ValueError("image count")
        data=base64.b64decode(blob,validate=True)
        if base64.b64encode(data)!=blob:
            raise ValueError("non-canonical image")
        template.append(body[off:start])
        values.append((hashlib.sha256(data).digest(),data))
        off=end
    template.append(body[off:])
    return b'\0'.join(template),values


def pack(body,prior):
    template,values=take_parts(body)
    meta=zlib.compress(template,1)
    out=[hashlib.sha256(body).digest(),UINT.pack(len(meta)),meta]
    hashes=set()
    hits=0
    for key,image in values:
        hashes.add(key)
        if key in prior:
            out.extend((UINT.pack(0),key))
            hits+=1
        else:
            out.extend((UINT.pack(len(image)),image))
    return b''.join(out),hashes,hits


def unpack(packet,prior):
    if not 36<=len(packet)<=LIMIT:
        raise ValueError("invalid packet size")
    buf=memoryview(packet)
    end=36+UINT.unpack_from(buf,32)[0]
    if end>len(buf):raise ValueError("incomplete metadata")
    z=zlib.decompressobj()
    meta=z.decompress(buf[36:end],LIMIT+1)
    if not z.eof or z.unused_data or len(meta)>LIMIT or meta.count(b'\0')>8:
        raise ValueError("invalid metadata")
    pieces=meta.split(b'\0')
    frames={};hits=0;total=len(meta)-len(pieces)+1
    for i in range(len(pieces)-1):
        if end+4>len(buf) or not pieces[i].endswith(TAG):
            raise ValueError("invalid field")
        size=UINT.unpack_from(buf,end)[0];end+=4
        if not size:
            key=bytes(buf[end:end+32]);end+=32
            if len(key)!=32 or key not in prior:raise ValueError("missing image")
            value=prior[key]
            hits+=1
        else:
            if end+size>len(buf) or total+4*((size+2)//3)>LIMIT:
                raise ValueError("invalid image size")
            data=buf[end:end+size];end+=size
            key=hashlib.sha256(data).digest()
            value=base64.b64encode(data)
        total+=len(value)
        if total>LIMIT:raise ValueError("request too large")
        pieces[i]+=value
        frames[key]=value
    if end!=len(buf):raise ValueError("trailing bytes")
    body=b''.join(pieces)
    if hashlib.sha256(body).digest()!=buf[:32]:
        raise ValueError("restored body mismatch")
    return body,frames,hits
