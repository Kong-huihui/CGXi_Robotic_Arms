"""Native scheduler resource masks inside the existing273PRB UL BWP.

No carrier, power, TDD, MCS, CRC or HARQ changes. PUCCH/PRACH exclusions
remain the native scheduler's responsibility. Actual allocations require logs.
"""
from pathlib import Path
import hashlib,re
from rf_channel_plan import validate_gnb
PROFILES={'low145':145,'low160':160,'low200':200,'low220':220,'full273':273}
PATTERN=r'(?m)^([ \t]*ul_prbblacklist[ \t]*=[ \t]*")([^"\n]*)(")'

def mask(name):
    count=PROFILES[name]
    return ','.join(map(str,range(count,272))) if count<273 else ''

def configure(text,name,plan):
    assert validate_gnb(text,plan)['prbs']==273
    found=list(re.finditer(PATTERN,text));assert len(found)==1 and found[0][2]=='135,136,137,138','Unreviewed starting blacklist'
    result=re.sub(PATTERN,lambda m:m[1]+mask(name)+m[3],text)
    assert re.sub(PATTERN,lambda m:m[1]+'135,136,137,138'+m[3],result)==text
    return result

def bind(manifest,config,name,plan):
    assert manifest['role']=='gnb' and manifest['command'].count('-O')==1
    assert manifest['command'][manifest['command'].index('-O')+1]==str(config)
    raw=config.read_bytes();assert validate_gnb(raw.decode(),plan)['prbs']==273
    found=list(re.finditer(PATTERN,raw.decode()));assert len(found)==1 and found[0][2]==mask(name)
    digest=hashlib.sha256(raw).hexdigest();assert manifest['files'][str(config)]==digest
    manifest['ul_prb_profile']={'name':name,'maximum_low_contiguous_prbs':PROFILES[name],
        'blacklist':mask(name),'full_bwp_prbs':273,'config_sha256':digest,'config_path':str(config),
        'helper_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'scope':'Native resource blacklist only; actual grant RBs/CRC must be measured; no calibratedRF claim'}
