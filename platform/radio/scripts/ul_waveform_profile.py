"""Native transform-precoding choice, with positive received RRC evidence."""
import re,xml.etree.ElementTree as ET
from ul_mcs_table_guard import gnb_block
def configure(text):
 clean,_,_,_=gnb_block(text)
 assert not re.search(r'\bmsg3_transformPrecoder\b',clean),'Existing waveform choice'
 starts=list(re.finditer(r'\bservingCellConfigCommon\s*=\s*\(\s*\{',clean));assert len(starts)==1
 o=starts[0].end()-1;depth=1;c=None
 for i in range(o+1,len(clean)):
  depth+=(clean[i]=='{')-(clean[i]=='}')
  if depth==0:c=i;break
 assert c is not None
 anchors=list(re.finditer(r'\bprach_ConfigurationIndex\s*=\s*98\s*;',clean[o+1:c]));assert len(anchors)==1
 pos=o+1+anchors[0].end();addition='\n      msg3_transformPrecoder = 0; // native ENUM enabled; dedicated PUSCH inherits\n'
 changed=text[:pos]+addition+text[pos:];assert changed[:pos]+changed[pos+len(addition):]==text
 pattern=r'(\bul_max_mcs\s*=\s*)28(\s*;)'
 changed,n=re.subn(pattern,lambda m:m[1]+'27'+m[2],changed);assert n==1,'DFT table3 requires nonreserved MCS ceiling27'
 return changed
def received_msg3(text,enabled):
 assert type(enabled) is bool
 nodes=[]
 for tag in ('msg3-transformPrecoder','msg3-TransformPrecoder'):
  found=re.findall('<'+tag+r'>.*?</'+tag+'>',text,re.S)
  assert text.count('<'+tag+'>')==text.count('</'+tag+'>')==len(found),'Incomplete Msg3 transform field'
  nodes+=found
 if enabled:
  assert nodes,'Positive received Msg3 transform field required'
  for node in nodes:assert [x.tag for x in ET.fromstring(node)]==['enabled'],'Received transform mode differs'
 else:assert not nodes,'Unexpected transform-precoding enable field'
 return {'enabled':enabled,'received_enable_records':len(nodes),'selection':'msg3-transformPrecoder inherited by absent dedicated PUSCH transformPrecoder','standard':'TS38.214 clause6.1.3'}
