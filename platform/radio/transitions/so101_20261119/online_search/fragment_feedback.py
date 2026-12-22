"""Count visible RTPS fragment-feedback headers during the UE application's exact response windows."""
from collections import Counter
import bisect,json,socket,struct,sys
from result import HERE,APP
from packet_stages import packets

def feedback(path,ue_ip):
    with path.open('rb') as f:
        head=f.read(24);link=struct.unpack_from('<I',head,20)[0]
        assert head[:4]==bytes.fromhex('d4c3b2a1') and link in (1,12,101)
        while h:=f.read(16):
            sec,usec,n,_=struct.unpack('<4I',h);b=f.read(n)
            if link==1:b=b[14:]
            if len(b)<40 or b[0]>>4!=4 or b[9]!=6:continue
            ih=4*(b[0]&15);data=b[ih+4*(b[ih+12]>>4):]
            if not data.startswith(b'RTCP') or data[14:18]!=b'RTPS':continue
            i=34;sender='ue' if socket.inet_ntoa(b[12:16])==ue_ip else 'gnb'
            while i+4<=len(data):
                kind,flags=data[i:i+2];length=int.from_bytes(data[i+2:i+4],'little' if flags&1 else 'big')
                if kind in (0x12,0x16):
                    yield sec+usec/1e6,sender,kind,struct.unpack_from('<I',data,4)[0]
                if not length:break
                i+=4+length

def run(case):
    folder=APP/'evidence'/case;read=lambda s:json.loads((folder/s).read_bytes())
    ip=read('application-result.json')['hosts']['ue']['ip'];clock=read('ue-clock-map.json')
    events=sorted(feedback(folder/'ue-userplane.pcap',ip));times=[v[0] for v in events]
    ups=sorted((t,k) for t,k in packets(folder/'ue-userplane.pcap') if k[0]==ip and k[3]==22660)
    tx_times=[v[0] for v in ups]
    counts=Counter();wire=Counter();example=None
    for a in read('ue-controller-attempts.json'):
        to_wall=lambda k:clock['unix']+(a[k]-clock['monotonic_ns'])/1e9
        left=to_wall('capture_ns');right=to_wall('received_ns' if a.get('received_ns') else 'failed_ns')
        span=events[bisect.bisect_left(times,left):bisect.bisect_right(times,right)]
        negative=[t for t,who,kind,_ in span if who=='gnb' and kind==0x12]
        counts['requests']+=1
        counts['visible_nack_frag']+=bool(negative)
        new_fragment=[v for v in span if negative and v[0]>min(negative) and v[1:3]==('ue',0x16)]
        counts['later_visible_data_frag']+=bool(new_fragment)
        if new_fragment and example is None:
            example={'request_id':a['request_id'],'events':[{'ms_after_observation':round((t-left)*1000,2),'sender':s,'rtps_submessage':hex(k),'rtcp_record_bytes':b} for t,s,k,b in span]}
        # Sum TCP payload seen at the UE, including protocol bytes and any retransmissions.
        window=ups[bisect.bisect_left(tx_times,left):bisect.bisect_right(tx_times,right)]
        wire[sum(k[-1] for _,k in window)]+=1
    out={'case':case,'counts':dict(counts),'most_common_uplink_TCP_payload_bytes':wire.most_common(8),'example':example,
         'scope':'Per-request free-running capture on UE TUN. Header counts are lower bounds because snaplen=128 and RTPS messages can start inside TCP segments. No payload contents retained in this report. NACK_FRAG is submessage 0x12, DATA_FRAG 0x16. TCP byte totals include RTPS framing, control, and retransmission.'}
    (HERE/(case+'-feedback.json')).write_text(json.dumps(out,indent=2)+'\n',newline='\n')
    print(case,counts,wire.most_common(3))
if __name__=='__main__':
    for case in sys.argv[1:]:run(case)
