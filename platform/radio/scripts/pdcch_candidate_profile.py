"""Native, bounded UESS candidate configuration; CRC and DCI budgets unchanged."""
from pathlib import Path
import hashlib,re,xml.etree.ElementTree as ET
from ul_mcs_table_guard import gnb_block
GNB_MAIN='6190e36c59956c472e56f4e9b9c7b01c0dd3bae3e7e0327cf8a4302f5c4e56d7'
UE_MAIN='4c91fc157a2cdbb3932c728b6bbd3f9dc60135d77d298491a82549f24971e20b'
SOURCE='85ebe6657a858334c107e31770c9aff9b29814d1153109e24fd411cc34720ae7'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def configure(text,count):
 assert count in (2,4)
 clean,direct,o,c=gnb_block(text);assert not re.search(r'\buess_agg_levels\b',clean)
 anchors=list(re.finditer(r'\bmin_rxtxtime\s*=\s*[468]\s*;',direct[o+1:c]));assert len(anchors)==1
 pos=o+1+anchors[0].end();addition=f'\n  uess_agg_levels = [0, {count}, 0, 0, 0];'
 changed=text[:pos]+addition+text[pos:];assert changed[:pos]+changed[pos+len(addition):]==text
 return changed
def bind(root,m,config,count):
 assert m['role']=='gnb' and count in (2,4)
 exe=Path(root)/'ran/build-dpdkrf/nr-softmodem';src=Path(root)/'ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c'
 assert sha(exe)==GNB_MAIN and sha(src)==SOURCE and m['files'][str(exe)]==GNB_MAIN
 clean,direct,o,c=gnb_block(Path(config).read_text());assert re.findall(r'\buess_agg_levels\s*=\s*\[\s*0\s*,\s*(\d+)\s*,\s*0\s*,\s*0\s*,\s*0\s*\]\s*;',direct[o+1:c])==[str(count)]
 m['pdcch_candidates']={'al2':count,'native_key':'uess_agg_levels','helper_sha256':sha(__file__),'gnb_main_sha256':GNB_MAIN,'ue_required_main_sha256':UE_MAIN,'scheduler_source_sha256':SOURCE,'per_UE_TDD_UL_DCI_budget':2}
def verify_received(raw,count):
 assert count in (2,4)
 text=re.sub(r'\x1b\[[0-9;]*m','',raw.decode('utf-8'));items=re.findall(r'<SearchSpace>.*?</SearchSpace>',text,re.S)
 assert items and text.count('<SearchSpace>')==text.count('</SearchSpace>')==len(items)
 records=[];uss=0
 for item in items:
  r=ET.fromstring(item);n=r.find('nrofCandidates');assert n is not None
  c=[int(list(n.find('aggregationLevel'+str(al)))[0].tag[1:]) for al in (1,2,4,8,16)]
  user=r.find('./searchSpaceType/ue-Specific') is not None
  if user:assert c==[0,count,0,0,0],'Received USS differs';uss+=1
  records.append({'id':int(r.findtext('searchSpaceId')),'coreset':int(r.findtext('controlResourceSetId')),'candidates':c,'ue_specific':user})
 assert uss>0
 return {'verified':True,'UE_specific_records':uss,'records':records,'scope':'Actual received ASN.1 candidate configuration, not RF certification or maximum UE capability'}
