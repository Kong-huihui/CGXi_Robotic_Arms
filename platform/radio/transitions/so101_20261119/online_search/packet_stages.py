"""Measure same-host TCP arrival spans. Retain completeness checks for each image burst."""
import bisect
import collections
import hashlib
import json
import socket
import struct
import sys
from pathlib import Path
from result import HERE, APP, stats

def packets(path):
    with path.open('rb') as f:
        head=f.read(24);assert head[:4]==bytes.fromhex('d4c3b2a1')
        link=struct.unpack_from('<I',head,20)[0];assert link in (1,12,101)
        while h:=f.read(16):
            sec,usec,n,_=struct.unpack('<IIII',h)
            raw=f.read(n);assert len(raw)==n
            if link==1:raw=raw[14:]
            if len(raw)<40 or raw[0]>>4!=4 or raw[9]!=6:continue
            ih=4*(raw[0]&15);length=struct.unpack_from('!H',raw,2)[0]
            if len(raw)<ih+20:continue
            sport,dport,seq=struct.unpack_from('!HHI',raw,ih)
            size=length-ih-4*(raw[ih+12]>>4)
            if size<=0:continue
            key=(socket.inet_ntoa(raw[12:16]),socket.inet_ntoa(raw[16:20]),sport,dport,seq,size)
            yield sec+usec/1e6,key

def summarize(case):
    d=APP/'evidence'/case
    read=lambda name:json.loads((d/name).read_bytes())
    result=read('application-result.json')
    ip=result['hosts']['ue']['ip']
    clocks={r:read(r+'-clock-map.json') for r in ('ue','gnb')}
    def wall(role,mono):
        x=clocks[role]
        return x['unix']+(mono-x['monotonic_ns'])/1e9
    uplink={r:[(t,k) for t,k in packets(d/(r+'-userplane.pcap')) if k[0]==ip] for r in clocks}
    ue=sorted(uplink['ue']);ts=[t for t,_ in ue]
    # TUN offload can expose one 16 kB segment on one host and many MSS-sized
    # segments on the other. Match the TCP byte interval, independent of segmentation.
    bases={}
    def offset(k):
        base=bases.setdefault(k[:4],k[4])
        return ((k[4]-base+2**31)%2**32)-2**31
    tracks=collections.defaultdict(list)
    for t,k in uplink['gnb']:
        first=offset(k)
        tracks[k[:4]].append((first,first+k[-1],t))
    tracks={key:sorted(v) for key,v in tracks.items()}
    starts={key:[v[0] for v in values] for key,values in tracks.items()}
    publish={r['response'][-1]:wall('gnb',r['monotonic_ns']) for line in (d/'gnb-bridge.jsonl').read_text().splitlines() if line.strip() and 'response' in (r:=json.loads(line))}
    timed={r['request_id']:r for r in read('ue-controller-responses.json')}
    rows=[]
    for a in read('ue-controller-attempts.json'):
        r=timed.get(a['request_id'])
        if not r:continue
        start=wall('ue',a['capture_ns']);stop=wall('ue',a['received_ns'])
        window=ue[bisect.bisect_left(ts,start):bisect.bisect_right(ts,stop)]
        if not window:continue
        flows=collections.defaultdict(list)
        for t,k in window:flows[k[:4]].append((t,k))
        flow,window=max(flows.items(),key=lambda item:sum(k[-1] for _,k in item[1]))
        if flow not in tracks:continue
        large=[(t,k) for t,k in window if k[-1]>=400]
        if not large:continue
        low=min(offset(k) for _,k in large);wire_end=max(offset(k)+k[-1] for _,k in window)
        size=sum(a['image_bytes'].values())
        if not (size<=wire_end-low<=2.15*size):continue
        high=low+size
        end=bisect.bisect_left(starts[flow],high)
        begin=bisect.bisect_left(starts[flow],low-65535)
        covered=0;front=low;arrivals=[]
        for a0,b0,t in tracks[flow][begin:end]:
            a0=max(a0,low);b0=min(b0,high)
            if b0<=max(front,a0):continue
            covered+=b0-max(front,a0);front=b0;arrivals.append(t)
        if covered<.97*(high-low) or not arrivals:continue
        first,last=min(arrivals),max(arrivals)
        age=(publish[a['request_id']]-last)*1000
        if age<0:continue
        sent=[];front=low
        for stamp,k in sorted(window):
            a0,b0=offset(k),min(high,offset(k)+k[-1])
            if a0<=front<b0:
                sent.append((stamp,b0-front));front=b0
            if front==high:break
        if front!=high:continue
        first_ms=sum(length for stamp,length in sent if stamp-sent[0][0]<=.001)
        rows.append(dict(id=a['request_id'],e2e_ms=r['e2e_ms'],inference_ms=r['inference_ms'],decode_ms=r['decode_ms'],
                         UE_prefix_emission_span_ms=1000*(sent[-1][0]-sent[0][0]),UE_payload_bytes_first_ms=first_ms,
                         capture_to_first_UE_upload_ms=1000*(large[0][0]-start),gNB_prefix_arrival_span_ms=1000*(last-first),
                         gNB_prefix_end_to_logged_reply_ms=age,UE_tcp_stream_bytes_in_window=wire_end-low))
    scope='Match main upload TCP stream by byte interval across captures. The prefix starts at the first large segment and has the same byte count as the JPEG pair. This includes encapsulation bytes and does not identify the exact last JPEG byte. Require 97% receiver coverage and report the full TCP stream interval separately including DDS retransmission and framing. Arrival span excludes travel of the first packet. gNB intervals use its own clock.'
    samples={k:stats([x[k] for x in rows]) for k in ['capture_to_first_UE_upload_ms','UE_prefix_emission_span_ms','gNB_prefix_arrival_span_ms','gNB_prefix_end_to_logged_reply_ms','decode_ms','inference_ms']}
    return dict(case=case,scope=scope,accepted_total=len(timed),covered=len(rows),stages_ms=samples,
                slowest=sorted(rows,key=lambda r:r['e2e_ms'],reverse=True)[:5],
                UE_payload_bytes_first_ms=stats([x['UE_payload_bytes_first_ms'] for x in rows]),
                UE_tcp_stream_bytes_in_window=stats([x['UE_tcp_stream_bytes_in_window'] for x in rows]),
                pcap_sha256={r:hashlib.sha256((d/(r+'-userplane.pcap')).read_bytes()).hexdigest() for r in clocks})
if __name__=='__main__':
    for case in sys.argv[1:]:
        obj=summarize(case)
        (HERE/(case+'-stages.json')).write_text(json.dumps(obj,indent=2)+'\n',newline='\n')
        print(case,obj['covered'],obj['stages_ms'],obj['slowest'][:1])
