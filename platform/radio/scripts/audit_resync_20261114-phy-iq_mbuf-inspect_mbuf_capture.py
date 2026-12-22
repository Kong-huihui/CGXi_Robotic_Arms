"""Read-only local packet/header and ring provenance inspection; no RF claims."""
from pathlib import Path
import argparse, hashlib, json, struct
OFFSETS=(0,1,31,32,1279,1280,2559,5119)
def sha(b): return hashlib.sha256(b).hexdigest()
def inspect(folder):
    folder=Path(folder); meta=json.loads((folder/'capture.json').read_text()); ev=json.loads((folder/'mbuf-evidence.json').read_text())
    first=meta['first_sample']//960; mask=(folder/'packet-validity.u8').read_bytes()
    assert meta['first_sample']%960==0 and len(mask)==5120
    assert ev['first_q']==first and len(ev['records'])==8
    full=[(folder/f'rx-channel-{c}.iq16').read_bytes() for c in range(2)]
    assert all(len(b)==4915200*4 for b in full)
    out={'scope':'Selected NIC mbuf to host ring provenance, not proof of analog RF activity or quality','first_q':first,'all_mask_fresh':all(x==1 for x in mask),'records':[]}
    for index,(off,entry) in enumerate(zip(OFFSETS,ev['records'])):
        assert entry['index']==index and entry['expected_q']==first+off
        raw=(folder/f'mbuf-{index:02d}.bin').read_bytes()
        record={'index':index,'bytes':len(raw),'sha256':sha(raw),'packet_metadata':{k:entry.get(k) for k in ('capture_state','physical_port','queue','pkt_len','data_len','nb_segs','duplicates')}}
        assert len(raw)>=50
        ethertype=struct.unpack_from('!H',raw,12)[0];version=raw[14]>>4;ihl=(raw[14]&15)*4
        total=struct.unpack_from('!H',raw,16)[0];proto=raw[23];frag=struct.unpack_from('!H',raw,20)[0]
        udp_at=14+ihl
        udp_len=struct.unpack_from('!H',raw,udp_at+4)[0] if len(raw)>=udp_at+8 else None
        word=int.from_bytes(raw[42:50],'little'); q=word&((1<<48)-1)
        record['headers']={'ethertype':hex(ethertype),'ip_version':version,'ip_header_bytes':ihl,'ip_total_length':total,'ip_protocol':proto,'ip_fragment_flags_offset':frag,'udp_length':udp_len,'data_word_le_hex':hex(word),'q':q,'header_tag':hex(word>>48)}
        record['fixed_offset_assumptions_match']=(ethertype==0x800 and version==4 and ihl==20 and proto==17 and frag&0x3fff==0)
        record['declared_lengths_match']=(total==len(raw)-14 and udp_len==len(raw)-34)
        record['q_matches_target']=(q==first+off and word>>48==0x1111)
        channels=[]
        for c in range(2):
            payload=raw[50+c*3840:50+(c+1)*3840]
            snap=(folder/f'ring-packet-{index:02d}-ch{c}.iq16').read_bytes()
            window=full[c][off*3840:(off+1)*3840]
            constant=len(payload)==3840 and payload==payload[:4]*960
            channels.append({'channel':c,'payload_sha256':sha(payload),'same_q_mask_fresh':mask[off]==1,'payload_equals_ring_slice':payload==snap,'ring_slice_equals_full_capture':snap==window,'constant_iq':constant,'constant_iq_value':list(struct.unpack('<hh',payload[:4])) if constant else None})
        record['channels']=channels;out['records'].append(record)
    out['all_packet_to_ring_equal']=all(c['payload_equals_ring_slice'] and c['ring_slice_equals_full_capture'] for r in out['records'] for c in r['channels'])
    out['all_q_targets_match']=all(r['q_matches_target'] for r in out['records'])
    out['all_selected_payloads_constant']=all(c['constant_iq'] for r in out['records'] for c in r['channels'])
    return out
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory');p.add_argument('--output');a=p.parse_args();r=inspect(a.directory);text=json.dumps(r,indent=2)+'\n'
    if a.output:Path(a.output).write_text(text,encoding='utf-8')
    else:print(text,end='')
