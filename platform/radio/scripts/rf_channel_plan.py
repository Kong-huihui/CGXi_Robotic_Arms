"""Reviewed n78 frequency plans; the default translates all anchors together.

This checks resource/frequency placement, not RF emissions or certification.
The earlier vendor-derived center3349.38MHz placed the nominal channel lower
edge620kHz below n78. The default1.44MHz translation keeps relative geometry.
The explicit3350.01MHz alternative keeps SSB fixed and changes that geometry.
"""
import hashlib
from pathlib import Path
import re

NAME='n78-100mhz-inband-20261114'
NOMINAL=3350820000
LEGACY_NOMINAL=3349380000
POINT_A_ARFCN=620112
SSB_ARFCN=623328
SSB_START=1488
CENTER_3350010='n78-100mhz-center3350010-20261116'
NAMES=(NAME,'n78-80mhz-334938-20261114',CENTER_3350010)
PLANS={NAME:(NOMINAL,100000000,273,POINT_A_ARFCN,SSB_ARFCN,SSB_START,1099),
       NAMES[1]:(LEGACY_NOMINAL,80000000,217,620688,623232,1152,16499),
       CENTER_3350010:(3350010000,100000000,273,620058,623328,1515,1099)}


def arfcn_hz(value):
    assert 600000<=value<=2016666
    return 3000000000+(value-600000)*15000


def values(name=NAME):
    nominal,bw,prbs,point_arfcn,ssb_arfcn,ssb_start,riv=PLANS[name]
    point=arfcn_hz(point_arfcn);ssb=arfcn_hz(ssb_arfcn)
    assert nominal==point+prbs*12*30000//2
    assert ssb==point+(ssb_start+120)*30000
    assert (ssb-3000000000)%1440000==0
    assert 3300000000<=nominal-bw//2 and nominal+bw//2<=3800000000
    result={'name':name,'band':78,'bandwidth_hz':bw,'prbs':prbs,'scs_hz':30000,'full_bwp_riv':riv,
            'nominal_hz':nominal,'center_arfcn':600000+(nominal-3000000000)//15000,
            'point_a_arfcn':point_arfcn,'point_a_hz':point,
            'ssb_arfcn':ssb_arfcn,'ssb_hz':ssb,'ssb_start_subcarrier':ssb_start,
            'gscn':7499+(ssb-3000000000)//1440000,
            'channel_lower_hz':nominal-bw//2,'channel_upper_hz':nominal+bw//2,
            'translation_from_legacy_hz':nominal-LEGACY_NOMINAL,
            'scope':'Frequency/resource placement only; RF EVM/ACLR and conformance are not measured'}
    if name==CENTER_3350010:
        # TS38.211 4.4.4.2: FR1 offsetToPointA/kSSB use the 15kHz grid.
        # This intentionally changes SSB-relative geometry; it is not a pure LO translation.
        offset_to_point_a=((ssb_arfcn-point_arfcn)//2//12-10)*2
        k_ssb=(ssb_arfcn-point_arfcn)%24
        first_carrier_offset=4096-prbs*12//2
        assert nominal%30000==0 and k_ssb%2==0
        assert (offset_to_point_a,k_ssb,ssb_start)==(252,6,1515)
        assert ssb_start==offset_to_point_a*6+k_ssb//2
        assert 0<=ssb_start and ssb_start+240<=prbs*12
        assert nominal-bw//2<=point-15000 and point+(prbs*12-1)*30000+15000<=nominal+bw//2
        result.update(offset_to_point_a=offset_to_point_a,k_ssb=k_ssb,
            first_carrier_offset=first_carrier_offset,
            ssb_fft_bin=(first_carrier_offset+ssb_start)%4096,
            comparison_scope='SSB stays3349.92MHz; LO/PointA move-810kHz versus current100MHz. SSB covers21PRB; possible left/right PDSCH selection changes. Hardware passband unknown.')
    return result



def field(text,key):
    matches=re.findall(r'(?m)^\s*'+re.escape(key)+r'\s*=\s*(\d+)\s*;',text)
    assert len(matches)==1,'Missing/duplicate active frequency-plan field: '+key
    return int(matches[0])


def configure_gnb(text,name=NAME):
    plan=values(name)
    expected={'dl_frequencyBand':78,'ul_frequencyBand':78,'dl_offstToCarrier':0,
              'ul_offstToCarrier':0,'dl_subcarrierSpacing':1,'ul_subcarrierSpacing':1,
              'dl_carrierBandwidth':273,'ul_carrierBandwidth':273,
              'dl_absoluteFrequencyPointA':620016,'absoluteFrequencySSB':623232,
              'initialDLBWPlocationAndBandwidth':1099,'initialULBWPlocationAndBandwidth':1099}
    for key,value in expected.items():assert field(text,key)==value,('Unexpected legacy base',key)
    assert not re.search(r'(?m)^\s*ul_absoluteFrequencyPointA\s*=',text),'Review explicit UL anchor before translation'
    for key,value in [('dl_absoluteFrequencyPointA',plan['point_a_arfcn']),('absoluteFrequencySSB',plan['ssb_arfcn']),
                      ('dl_carrierBandwidth',plan['prbs']),('ul_carrierBandwidth',plan['prbs']),
                      ('initialDLBWPlocationAndBandwidth',plan['full_bwp_riv']),('initialULBWPlocationAndBandwidth',plan['full_bwp_riv'])]:
        text,count=re.subn(r'(?m)^(\s*'+re.escape(key)+r'\s*=\s*)\d+(\s*;)',
                          lambda m:m[1]+str(value)+m[2],text)
        assert count==1
    # Replace two stale vendor comments; runtime values above are authoritative.
    text=text.replace('# this is 3900.60 MHz + (134 PRBs + 4 SCs)@30kHz SCS (GSCN: 8158)',
                      '# SSB frequency and GSCN are recorded in the case rf_channel_plan manifest')
    text=text.replace('# this is 3900.60 MHz','# Point A and full channel placement are verified by rf_channel_plan.py')
    validate_gnb(text,name)
    return text


def validate_gnb(text,name=NAME):
    plan=values(name)
    for key,value in {'dl_absoluteFrequencyPointA':plan['point_a_arfcn'],'absoluteFrequencySSB':plan['ssb_arfcn'],
                      'dl_frequencyBand':78,'ul_frequencyBand':78,'dl_offstToCarrier':0,'ul_offstToCarrier':0,
                      'dl_subcarrierSpacing':1,'ul_subcarrierSpacing':1,
                      'dl_carrierBandwidth':plan['prbs'],'ul_carrierBandwidth':plan['prbs'],
                      'initialDLBWPlocationAndBandwidth':plan['full_bwp_riv'],'initialULBWPlocationAndBandwidth':plan['full_bwp_riv']}.items():
        assert field(text,key)==value,('Frequency-plan mismatch',key)
    return plan


def manifest_binding(name=NAME):
    return {**values(name),'helper_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def verify_binding(binding):
    assert binding==manifest_binding(binding['name']),'RF channel plan or helper provenance mismatch'
    return binding['nominal_hz']
