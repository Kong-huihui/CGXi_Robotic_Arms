"""Preserve the failedUDP40 check; never accept the client's false zero loss."""
import hashlib
import json
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
parser=argparse.ArgumentParser()
parser.add_argument('--case',choices=['uludp40_291_20261119','uludp25_292_20261119'],default='uludp40_291_20261119')
args=parser.parse_args()
case=args.case
offered=40 if case=='uludp40_291_20261119' else 25
number=291 if offered==40 else 292
folder = ROOT/'evidence'/(case+'-udp')
client = json.loads((folder/'client.json').read_bytes())
server = json.loads((folder/'server.json').read_bytes())
rows = [x['sum'] for x in server['intervals']]
raw = server['end']['sum']
peer = client['end']['sum_received']
sender = client['end']['sum_sent']
assert all(x.get('sender') is False and not x.get('omitted') for x in rows)
assert all(abs(a['end']-b['start']) < .005 for a,b in zip(rows,rows[1:]))
size = sum(x['bytes'] for x in rows)
lost = sum(x['lost_packets'] for x in rows)
packets = sum(x['packets'] for x in rows)
assert raw['bytes'] == 0 and peer['bytes'] == size > 0
assert lost == raw['lost_packets'] > 0 and peer['lost_packets'] == 0
assert packets == raw['packets'] == sender['packets'] == peer['packets']
assert size == (packets-lost)*1200 and sender['bytes'] == packets*1200
seconds = rows[-1]['end']-rows[0]['start']
assert abs(seconds-raw['seconds']) < .005 and raw['seconds'] == peer['seconds']
diagnostic = {'case':case,'protocol':'UDP','direction':'ul','offered_mbps':offered,
    'requested_seconds':180,'accepted':False,'full_window':False,
    'duration_within_requested_tolerance':179.5<=seconds<=182,
    'reason':'Strictreceiver audit rejectedclient/server lost_packets mismatch. Positivepacketloss ispreserved, notroundedtozero.',
    'diagnostic_receiver':{'bytes':size,'seconds':seconds,'receiver_mbps':size*8/seconds/1e6,
                           'lost_packets':lost,'packets':packets,'lost_percent':100*lost/packets},
    'receiver_tail_after_sender_seconds':seconds-sender['seconds'],
    'crosschecks':{'server_intervals_match_client_received_bytes':True,
                  'server_intervals_match_server_lost_count':True,
                  'received_bytes_equal_total_minus_lost_times1200':True,
                  'client_false_zero_loss_rejected':True},
    'raw_receiver_summary_bytes':0,'raw_client_receiver_lost_packets':0,
    'source_sha256':{name:hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in ('client.json','server.json')},
    'scope':'Derived diagnostic only. OriginalJSON preserved; noresult.json synthesized, noacceptanceguard weakened, nozero-lossservice or50Mbpscapacity pass.'}
(folder/'diagnostic-rejection.json').write_text(json.dumps(diagnostic,indent=2)+'\n')
(Path(__file__).parent/f'udp{number}-diagnostic.json').write_text(json.dumps(diagnostic,indent=2)+'\n')
print(json.dumps(diagnostic))
