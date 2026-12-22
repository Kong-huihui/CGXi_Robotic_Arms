"""Select UDP receiver counters without confusing offered rate with delivery.

Some captured iperf JSON has zero bytes in the server's final aggregate while
its actual receive intervals and the receiver summary returned to the client
agree. Preserve that inconsistency and accept only an exact cross-check.
"""
import math

def select_receiver(client,server,direction):
    receiver=client if direction=='dl' else server
    end=receiver.get('end',{})
    raw=end.get('sum_received') or end.get('sum')
    if not raw:return None,{'reconciled':False,'reason':'No receiver summary'}
    intervals=[r['sum'] for r in receiver.get('intervals',[])]
    actual_bytes=sum(r['bytes'] for r in intervals)
    if raw.get('bytes')!=0 or actual_bytes==0:
        return raw,{'reconciled':False,'source':'receiver_final_summary'}
    assert direction=='ul','Unexpected downlink UDP counter inconsistency'
    assert intervals and all(r.get('sender') is False and not r.get('omitted') and r['bytes']>=0 for r in intervals)
    assert all(abs(a['end']-b['start'])<.005 for a,b in zip(intervals,intervals[1:]))
    peer=client['end']['sum_received']
    assert peer.get('sender') is False and peer['bytes']==actual_bytes>0
    for key in ('seconds','start','end','packets','lost_packets','lost_percent','jitter_ms'):
        assert peer[key]==raw[key],('UDP receiver summary mismatch',key)
    assert abs(intervals[0]['start']-raw['start'])<.005 and abs(intervals[-1]['end']-raw['end'])<.005
    assert math.isclose(peer['bits_per_second'],8*actual_bytes/peer['seconds'],rel_tol=1e-9)
    return peer,{'reconciled':True,'source':'client.end.sum_received verified against independent server receive intervals',
        'raw_server_final_summary':raw,'server_interval_bytes':actual_bytes,'server_interval_count':len(intervals),
        'explanation':'Original server final bytes are zero despite nonzero receive intervals. No sender-byte or offered-rate substitution.'}
