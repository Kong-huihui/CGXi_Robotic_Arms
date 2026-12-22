"""Admission must fail for missing, malformed, mismatched or stale control state."""
import copy
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from verify_ue_control import verify,PREFIX

s={'phase':'startup','state_verified':True,'queued_target':6,'completed':6,
   'attempts':7,'retries':1,'mismatch_mask':0,
   'expected':{'rx_hz':3349380000,'tx_hz':3349380000,'rate':1,
               'rx_gain':[30]*4,'tx_att':[0]*4,'trigger':31}}
s['observed']=copy.deepcopy(s['expected'])
f=copy.deepcopy(s)
f['phase']='frequency'
f['expected']['rx_hz']=f['expected']['tx_hz']=3349379533
f['observed']=copy.deepcopy(f['expected'])
def log(start=s,frequency=f,request='1freq = 3349379533 3349379533'):
    return '\n'.join([PREFIX+json.dumps(start),request,PREFIX+json.dumps(frequency)])
assert verify(log())['state_verified']
assert not verify('')['state_verified']
assert not verify(PREFIX+'not JSON')['state_verified']
assert not verify(log(request='1freq = 3349379991 3349379991'))['state_verified']
assert not verify(log()+ '\nDPDKRF_UE_CONTROL_FAILURE timeout')['state_verified']
for field,value in [('state_verified',False),('completed',5),('mismatch_mask',1)]:
    bad=copy.deepcopy(s);bad[field]=value
    assert not verify(log(start=bad))['state_verified']
for key,value in [('rx_hz',3349379528),('rate',0),('rx_gain',[20]*4),('trigger',0)]:
    bad=copy.deepcopy(f);bad['observed'][key]=value
    assert not verify(log(frequency=bad))['state_verified']
bad=copy.deepcopy(s);bad['expected']['rx_hz']=3349379528;bad['observed']=copy.deepcopy(bad['expected'])
assert not verify(log(start=bad))['state_verified']
assert not verify(log(),rxgain=20)['state_verified']
print('14 control-state admission cases passed')
