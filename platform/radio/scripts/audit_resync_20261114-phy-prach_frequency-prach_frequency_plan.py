"""Local proposal helpers only. No SSH, RF, process or file mutation on import."""
import re
import xml.etree.ElementTree as ET

EXPECTED={
 'dl_frequencyBand':78,'ul_frequencyBand':78,'dl_offstToCarrier':0,'ul_offstToCarrier':0,
 'dl_subcarrierSpacing':1,'ul_subcarrierSpacing':1,'dl_carrierBandwidth':273,'ul_carrierBandwidth':273,
 'dl_absoluteFrequencyPointA':620112,'absoluteFrequencySSB':623328,
 'initialDLBWPlocationAndBandwidth':1099,'initialULBWPlocationAndBandwidth':1099,
 'initialULBWPsubcarrierSpacing':1,'prach_ConfigurationIndex':98,'prach_msg1_FDM':0,
 'prach_RootSequenceIndex_PR':2,'prach_RootSequenceIndex':1,'msg1_SubcarrierSpacing':1,
 'zeroCorrelationZoneConfig':12,'restrictedSetConfig':0,
 'referenceSubcarrierSpacing':1,'dl_UL_TransmissionPeriodicity':6,
 'nrofDownlinkSlots':7,'nrofDownlinkSymbols':6,'nrofUplinkSlots':2,'nrofUplinkSymbols':4,
}

def uncomment(text):
    # These OAI templates use line comments and may contain block comments.
    text=re.sub(r'/\*.*?\*/',lambda m:'\n'*m[0].count('\n'),text,flags=re.S)
    return '\n'.join(re.split(r'#|//',line,maxsplit=1)[0] for line in text.splitlines())

def field(text,key,default=None):
    matches=re.findall(r'(?m)^\s*'+re.escape(key)+r'\s*=\s*(-?\d+)\s*[,;]',uncomment(text))
    if not matches and default is not None:return default
    if len(matches)!=1:raise ValueError('Missing or duplicate active field '+key)
    return int(matches[0])

def geometry(start):
    if type(start) is not int or start not in (0,100):raise ValueError('Reviewed choices are0 or100 only')
    nrbs,scs,first_bwp,fdm,nrarb=273,30000,0,1,12
    if start<0 or start+fdm*nrarb>nrbs:raise ValueError('PRACH occasions leave initial UL BWP')
    k1=[first_bwp+start+nrarb*f for f in range(fdm)]
    first_bin=(4096-6*nrbs+12*k1[0]+2)%4096
    low=(first_bin-4096)*scs;high=low+138*scs
    common_pucch=sorted({q for r in range(16) for q in [(r%8)//2,nrbs-1-(r%8)//2]})
    assert not set(range(start,start+12))&set(common_pucch) if start==100 else True
    return {'frequency_start_prb':start,'UL_BWP_start':0,'UL_BWP_length':273,'UL_BWP_RIV':1099,
      'fd_occasions':1,'per_occasion_PRBs':12,'occasion_k1_PRBs':k1,'allocated_PRBs':[start,start+11],
      'fft_first_bin':first_bin,'fft_last_bin':first_bin+138,'kbar':2,'relative_subcarrier_centers_hz':[low,high],
      'absolute_subcarrier_centers_hz':[3350820000+low,3350820000+high],
      'active_subcarrier_span_hz':139*scs,'allocation_width_hz':12*12*scs,
      'RA_RNTIs_for_symbol0_and4_slot19':[1+s+14*19 for s in [0,4]],
      'common_PUCCH_index0_PRBs':common_pucch,'common_PUCCH_symbols':[12,13],
      'PRACH_occasion_symbol_spans':[[0,3],[4,7]],'initial_PUCCH_time_overlap':False,
      'scope':'Reviewed initial-access placement only. Dedicated PUCCH/SRS and loaded PUSCH allocator collision handling require their actual scheduling records; this helper does not certify all later traffic.'}

def validate_config(text,expected_start):
    for key,value in EXPECTED.items():
        if field(text,key)!=value:raise ValueError('Unsupported current profile: '+key)
    if field(text,'prach_msg1_FrequencyStart')!=expected_start:raise ValueError('PRACH frequency-start mismatch')
    if field(text,'pucch_ResourceCommon',0)!=0:raise ValueError('Reaudit another common PUCCH resource set')
    return geometry(expected_start)

def configure(text,start=100):
    validate_config(text,0)
    if start not in (0,100):raise ValueError('Reviewed choices are0 or100 only')
    if start==0:return text
    # An anchored replacement changes the one active scalar, preserving all other bytes.
    pattern=r'(?m)^(\s*prach_msg1_FrequencyStart\s*=\s*)0(\s*;)'
    changed,count=re.subn(pattern,lambda m:m[1]+'100'+m[2],text)
    if count!=1:raise ValueError('Unsafe config replacement count')
    validate_config(changed,100)
    return changed

def verify_sib_log(text,expected_start):
    blocks=re.findall(r'<uplinkConfigCommon>.*?</uplinkConfigCommon>',text,re.S)
    if not blocks:raise ValueError('No complete received uplinkConfigCommon')
    checks=[]
    for block in blocks:
        try:root=ET.fromstring(block)
        except ET.ParseError as exc:raise ValueError('Interleaved or malformed SIB log') from exc
        def val(path):
            node=root.find(path)
            if node is None or node.text is None:raise ValueError('Missing received SIB '+path)
            return int(node.text.strip())
        if val('.//SCS-SpecificCarrier/carrierBandwidth')!=273:raise ValueError('Received carrier bandwidth mismatch')
        if val('.//SCS-SpecificCarrier/offsetToCarrier')!=0:raise ValueError('Received carrier offset mismatch')
        if val('.//genericParameters/locationAndBandwidth')!=1099:raise ValueError('Received BWP mismatch')
        for path in ['.//SCS-SpecificCarrier/subcarrierSpacing/kHz30','.//genericParameters/subcarrierSpacing/kHz30','.//msg1-SubcarrierSpacing/kHz30','.//msg1-FDM/one','.//restrictedSetConfig/unrestrictedSet']:
            if root.find(path) is None:raise ValueError('Received SIB mode mismatch '+path)
        if val('.//prach-ConfigurationIndex')!=98 or val('.//msg1-FrequencyStart')!=expected_start:raise ValueError('Received PRACH location mismatch')
        if val('.//zeroCorrelationZoneConfig')!=12 or val('.//prach-RootSequenceIndex/l139')!=1:raise ValueError('Received PRACH sequence mismatch')
        if val('.//pucch-ResourceCommon')!=0:raise ValueError('Received common PUCCH mismatch')
        checks.append(True)
    calls=re.findall(r'placing PRACH in position (\d+), Msg1/MsgA-Preamble frequency start (\d+) \(k1 (\d+)\)',text)
    if not calls:raise ValueError('No actual PRACH generation frequency log')
    # Existing generator INFO prints component index2*k, k1 as both latter fields.
    expected_component=2*geometry(expected_start)['fft_first_bin']
    if any(tuple(map(int,c))!=(expected_component,expected_start,expected_start) for c in calls):raise ValueError('Generator frequency mapping differs from received SIB')
    return {'received_complete_SIB_blocks':len(checks),'actual_PRACH_generation_logs':len(calls),'all_SIB_and_generator_frequency_values_match':True,'geometry':geometry(expected_start),'proof_limit':'Received SIB and generator location logs; not FPGA LO, RF radiation or successful RA.'}
