"""Native NR TDD profiles for the 30kHz,5ms testbed; no scheduler overrides.

TS38.331 TDD-UL-DL-Pattern defines consecutive full DL/UL slots and edge
symbols. Named profiles explicitly record the special slot; PRACH98 remains.
This checks signalled structure, not RF conformance or neighbouring-cell sync.
"""
import hashlib,re,xml.etree.ElementTree as ET
from pathlib import Path
PROFILES={'dl7ul2':(7,2),'dl5ul4':(5,4),'dl3ul6':(3,6),'dl3ul6s10':(3,6),'dl3ul6s4':(3,6)}
def values(name):
    dl,ul=PROFILES[name]
    sd,su={'dl3ul6s10':(10,0),'dl3ul6s4':(4,6)}.get(name,(6,4))
    assert dl+1+ul==10
    return {'name':name,'period_ms':5,'scs_khz':30,'downlink_slots':dl,'uplink_slots':ul,
            'special_downlink_symbols':sd,'special_flexible_symbols':14-sd-su,'special_uplink_symbols':su,
            'uplink_symbol_fraction':(ul*14+su)/140,'downlink_symbol_fraction':(dl*14+sd)/140}
def field(text,key):
    clean=re.sub(r'/\*.*?\*/|//[^\n]*|#[^\n]*','',text,flags=re.S)
    found=re.findall(r'(?m)^\s*'+re.escape(key)+r'\s*=\s*(\d+)\s*;',clean)
    assert len(found)==1,'Missing or duplicate native TDD field '+key
    return int(found[0])
def configure(text,name):
    if name is None:return text
    v=values(name)
    for key,expected in {'dl_subcarrierSpacing':1,'ul_subcarrierSpacing':1,'dl_UL_TransmissionPeriodicity':6,
        'nrofDownlinkSlots':7,'nrofUplinkSlots':2,'nrofDownlinkSymbols':6,'nrofUplinkSymbols':4,
        'prach_ConfigurationIndex':98,'ssb_PositionsInBurst_Bitmap':1}.items():
        assert field(text,key)==expected,('Unreviewed starting configuration',key)
    for key,val in [('nrofDownlinkSlots',v['downlink_slots']),('nrofUplinkSlots',v['uplink_slots']),
                    ('nrofDownlinkSymbols',v['special_downlink_symbols']),('nrofUplinkSymbols',v['special_uplink_symbols'])]:
        text,count=re.subn(r'(?m)^(\s*'+key+r'\s*=\s*)\d+(\s*;)',lambda m:m[1]+str(val)+m[2],text)
        assert count==1
    return text
def binding(name):
    return {**values(name),'helper_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
def verify_received(raw,expected):
    assert expected==binding(expected['name']),'TDD helper/profile changed'
    text=re.sub(r'\x1b\[[0-9;]*m','',raw.decode('utf8',errors='strict'))
    tag='tdd-UL-DL-ConfigurationCommon'
    items=re.findall('<'+tag+'>.*?</'+tag+'>',text,re.S)
    assert items and text.count('<'+tag+'>')==text.count('</'+tag+'>')==len(items),'Incomplete or missing received TDD configuration'
    for item in items:
        root=ET.fromstring(item);assert [x.tag for x in root.find('referenceSubcarrierSpacing')]==['kHz30']
        assert root.find('pattern2') is None
        p=root.find('pattern1');assert p is not None and [x.tag for x in p.find('dl-UL-TransmissionPeriodicity')]==['ms5']
        assert p.find('dl-UL-TransmissionPeriodicity-v1530') is None
        for key,val in [('nrofDownlinkSlots',expected['downlink_slots']),('nrofUplinkSlots',expected['uplink_slots']),
                        ('nrofDownlinkSymbols',expected['special_downlink_symbols']),('nrofUplinkSymbols',expected['special_uplink_symbols'])]:
            assert len(p.findall(key))==1 and p.findtext(key).strip()==str(val),'Received TDD differs: '+key
    return {'verified':True,'records':len(items),'profile':expected,'scope':'Actual UE received common TDD pattern; scheduled utilization checked separately'}
