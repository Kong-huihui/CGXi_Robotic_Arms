"""Read-only proof for the native UL table0 option; no radio or protocol mutation."""
import argparse,hashlib,json,os,re,time,xml.etree.ElementTree as ET
from pathlib import Path
ROOTS={'gnb':Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'),'ue':Path('/home/kong/fix_oran/hardware_migration_20261113')}
MAIN_SHA={'gnb':'6190e36c59956c472e56f4e9b9c7b01c0dd3bae3e7e0327cf8a4302f5c4e56d7','ue':'ee64cf51af3c9f515ab1385e96687b0a387b50e1cd5b44a726a67a401545febe'}
NATIVE={
 'openair2/GNB_APP/gnb_config.c':'8532a4eb8c978be6bb7ed814225d46342ad1db70b785523c3ef337b8f94f5f71',
 'openair2/GNB_APP/gnb_paramdef.h':'6db3f5dbf52382b0f613328ba40bfaf6cb1bfc4dde9c7f196dfb948dc54500cd',
 'openair2/LAYER2/NR_MAC_gNB/nr_radio_config.c':'b3667aabc279c4af3ddbe1b18760f2b90e1a9ac4754b692f7c924039eafbcaa6',
 'openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c':'8b765c9436a48882b57940eae1da82fa80f471e1ac8553bae5b3e699e5b63e7d'}
MAX_LOG=512*1024*1024
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ident(st):return [st.st_dev,st.st_ino]
def ticks(proc):return int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
def mask(text):
 return re.sub(r'"(?:\\.|[^"\\])*"|/\*.*?\*/|//[^\n]*|\#[^\n]*',lambda m:''.join('\n' if x=='\n' else ' ' for x in m[0]),text,flags=re.S)
def gnb_block(text):
 clean=mask(text);found=list(re.finditer(r'\bgNBs\s*=\s*\(\s*\{',clean));assert len(found)==1,'Exactly one gNBs list required'
 opening=clean.rfind('{',found[0].start(),found[0].end());depth=1;closing=None
 for i in range(opening+1,len(clean)):
  depth+=(clean[i]=='{')-(clean[i]=='}')
  if depth==0:closing=i;break
 assert closing is not None and re.match(r'\s*\)\s*;',clean[closing+1:]),'Single gNB instance required'
 assert clean[:found[0].start()].count('{')==clean[:found[0].start()].count('}'),'gNBs must be top-level'
 direct=list(clean)
 depth=0
 for i in range(opening+1,closing):
  if clean[i]=='{':depth+=1
  if depth:direct[i]=' '
  if clean[i]=='}':depth-=1
 return clean,''.join(direct),opening,closing
def value(text):
 clean,direct,o,c=gnb_block(text);matches=list(re.finditer(r'\bforce_UL256qam_off\b',clean))
 assert len(matches)==1 and o<matches[0].start()<c,'Missing/duplicate/wrong-scope UL table key'
 assert re.findall(r'\bforce_UL256qam_off\s*=\s*(\d+)\s*;',direct[o+1:c])==['1'],'Native UL table value/scope mismatch'
 return 1
def configure(text,enabled):
 assert type(enabled) is bool
 if not enabled:return text
 clean,direct,o,c=gnb_block(text)
 assert not re.search(r'\bforce_UL256qam_off\b',clean),'Refusing existing UL override'
 anchors=list(re.finditer(r'\bmin_rxtxtime\s*=\s*[468]\s*;',direct[o+1:c]));assert len(anchors)==1,'Missing native anchor'
 pos=o+1+anchors[0].end();addition='\n  force_UL256qam_off = 1;'
 changed=text[:pos]+addition+text[pos:];assert value(changed)==1
 assert changed[:pos]+changed[pos+len(addition):]==text
 return changed
def bind(root,work,m):
 root,work=Path(root),Path(work);role=m['role'];assert role in ROOTS and root==ROOTS[role]
 assert work.parent==root/'private' and work.resolve()==work and re.fullmatch('[A-Za-z0-9_-]+',work.name)
 assert m['experiment_options'].get('force_ul_64qam') is True
 exe=root/'ran/build-dpdkrf'/('nr-softmodem' if role=='gnb' else 'nr-uesoftmodem')
 cmd=m['command'];assert cmd[:2]==['taskset','-c'] and cmd[3]==str(exe) and m['files'][str(exe)]==MAIN_SHA[role]
 assert sha(exe)==MAIN_SHA[role] and not exe.is_symlink()
 table_index=3 if m['experiment_options'].get('ul_transform_precoding',False) else 0
 result={'expected_table_index':table_index,'schema':1,'case':work.name,'role':role,'mode':'native-ul-table3-transform-v1' if table_index==3 else 'native-ul-table0-v1','helper_sha256':sha(__file__),'main_sha256':MAIN_SHA[role]}
 if role=='gnb':
  cfg=work/'run.conf';assert cmd.count('-O')==1 and cmd[cmd.index('-O')+1]==str(cfg)
  assert not any('force_UL256qam_off' in x or x.startswith('--gNBs') for x in cmd),'Conflicting native override'
  assert not cfg.is_symlink() and cfg.resolve()==cfg and sha(cfg)==m['files'][str(cfg)] and value(cfg.read_text())==1
  sources={str(root/'ran'/k):v for k,v in NATIVE.items()}
  for name,digest in sources.items():assert sha(name)==digest and not Path(name).is_symlink(),'Native UL config source changed'
  if table_index==3:
   assert re.findall(r'\bmsg3_transformPrecoder\s*=\s*(\d+)\s*;',mask(cfg.read_text()))==['0']
   assert re.findall(r'\bul_max_mcs\s*=\s*(\d+)\s*;',mask(cfg.read_text()))==['27']
  result.update(config_path=str(cfg),config_sha256=sha(cfg),force_UL256qam_off=1,native_sources=sources)
 else:
  assert cmd.count('--log_config.ASN1_debug')==1 and cmd[cmd.index('--log_config.ASN1_debug')+1]=='1','Full received ASN.1 required'
  assert m['experiment_options'].get('ue_prach_linear_amp') in (32,64,128),'Registered current UE required'
 return result
def gnb_tables(raw,expected_table=0):
 assert expected_table in (0,3)
 assert isinstance(raw,bytes)
 rows=[]
 for line in raw.splitlines(keepends=True):
  if b'ulsch_rounds' not in line:continue
  assert line.endswith(b'\n'),'Partial UL table record'
  text=re.sub(rb'\x1b\[[0-9;]*m',b'',line)
  m=re.search(rb'UE ([0-9a-f]+): ulsch_rounds \d+/\d+/\d+/\d+,.*? MCS \((\d+)\) (\d+) \(Qm (\d+)',text)
  assert m,'Malformed native UL periodic record'
  rnti,table,index,qm=int(m[1],16),int(m[2]),int(m[3]),int(m[4]);assert table==expected_table and 0<=index<=(27 if expected_table==3 else 28) and qm in (2,4,6),'Actual gNB UL table/index differs from explicit waveform profile'
  rows.append({'rnti':rnti,'table':table,'mcs':index,'qm':qm})
 assert rows,'No positive native UL table evidence'
 return {'state_verified':True,'actual_ul_table':expected_table,'periodic_records':len(rows),'rntis':sorted({r['rnti'] for r in rows}),'scope':'Native UL-specific MCS(table) print; not DL modulation or forced MCS proof'}
def post_pdu_gnb_row(log,prefix,identity,expected_table=0):
 """Called by the PDU-ready gate; require a newly appended complete UL row."""
 offset=len(prefix);deadline=time.monotonic()+4
 while True:
  assert not log.is_symlink()
  with log.open('rb') as f:
   st=os.fstat(f.fileno());assert ident(st)==identity and st.st_size<=MAX_LOG;raw=f.read(st.st_size)
  assert raw.startswith(prefix),'PDU gate log prefix changed'
  fresh=raw[offset:]
  # Exclude any line straddling the initial fstat byte boundary.
  if not prefix.endswith(b'\n'):fresh=fresh.split(b'\n',1)[1] if b'\n' in fresh else b''
  fresh=fresh[:fresh.rfind(b'\n')+1]
  if b'ulsch_rounds' in fresh:
   observed=gnb_tables(fresh,expected_table)
   observed.update(after_pdu_gate_offset=offset,new_periodic_records=observed['periodic_records'])
   return raw[:raw.rfind(b'\n')+1],observed
  assert time.monotonic()<deadline,'No fresh UL table record after PDU-ready gate'
  time.sleep(.2)
def ue_rrc(raw,transform_precoding=False):
 assert isinstance(raw,bytes)
 text=re.sub(r'\x1b\[[0-9;]*m','',raw.decode('utf8',errors='strict'))
 from ul_waveform_profile import received_msg3
 waveform=received_msg3(text,transform_precoding)
 start=list(re.finditer(r'<CellGroupConfig>',text));complete=list(re.finditer(r'<CellGroupConfig>.*?</CellGroupConfig>',text,re.S))
 assert start and len(start)==len(complete),'Missing or incomplete received CellGroupConfig'
 assert len(re.findall(r'</CellGroupConfig>',text))==len(complete),'Orphan or nested CellGroupConfig'
 records=[]
 for match in complete:
  root=ET.fromstring(match[0]);assert root.tag=='CellGroupConfig'
  ul=root.findall('./spCellConfig/spCellConfigDedicated/uplinkConfig');assert len(ul)==1,'Explicit received UL context required'
  u=ul[0];active=u.findall('firstActiveUplinkBWP-Id');assert len(active)==1 and (active[0].text or '').strip()=='0','Only actual initial UL BWP0 supported'
  assert not u.findall('uplinkBWP-ToAddModList') and not u.findall('uplinkBWP-ToReleaseList'),'Additional UL BWPs unsupported'
  bwps=u.findall('initialUplinkBWP');assert len(bwps)==1,'Unique initial UL BWP required'
  choices=bwps[0].findall('pusch-Config');assert len(choices)==1 and len(u.findall('.//pusch-Config'))==1,'Unique PUSCH configuration required'
  assert [x.tag for x in choices[0]]==['setup'],'PUSCH SetupRelease must contain setup only'
  p=choices[0][0];assert p.find('mcs-Table') is None and p.find('mcs-TableTransformPrecoder') is None,'Received UL table override is present'
  tp=p.findall('transformPrecoder')
  if transform_precoding:assert not tp,'This native profile requires inherited transform precoding'
  else:assert not tp or (len(tp)==1 and [x.tag for x in tp[0]]==['disabled']),'Unexpected dedicated transform mode'
  ra=p.findall('resourceAllocation');tx=p.findall('txConfig')
  assert len(ra)==1 and [x.tag for x in ra[0]]==['resourceAllocationType1'],'Unique resourceAllocationType1 required'
  assert len(tx)==1 and [x.tag for x in tx[0]]==['codebook'],'Unique codebook txConfig required'
  assert len(p.findall('maxRank'))==1 and p.findtext('maxRank').strip()=='1','Unexpected UL layer context'
  records.append({'start':match.start(),'end':match.end(),'active_bwp':0,'pusch_table_field_absent':True})
 tail=text[complete[-1].end():]
 assert '[MAC]    [UE 0] Applying CellGroupConfig from gNodeB' in tail,'Latest received cell config lacks application evidence'
 assert 'Generating RRCReconfigurationComplete' in tail,'Latest received reconfiguration not completed'
 return {'state_verified':True,'waveform':waveform,'received_cell_group_records':len(records),'latest_active_ul_bwp':0,'pusch_mcs_table_absent':True,'native_default_table':3 if transform_precoding else 0,'latest_reconfiguration_complete':True,
         'scope':'Complete UE-received initial UL BWP/PUSCH setup with absent optional table and actual apply/complete logs; not absence of qam256 in arbitrary text'}
def ue_live(root,work,m):
 from ue_prach_linear_amp import verify_live as registered
 assert m['ul_mcs_table']==bind(root,work,m)
 log=work/'radio.log';assert not log.is_symlink()
 with log.open('rb') as f:
  st=os.fstat(f.fileno());assert st.st_size<=MAX_LOG;raw=f.read(st.st_size)
 # Registered verifier reads text with universal newlines; retain raw bytes below for identity/hash proof.
 text=raw.decode('utf8',errors='strict').replace('\r\n','\n').replace('\r','\n')
 proof=registered(root,work,m,text);assert proof['state_verified'] is True
 pid=proof['identity']['pid'];proc=Path('/proc')/str(pid);start=proof['identity']['start_ticks']
 observed=ue_rrc(raw,m['experiment_options'].get('ul_transform_precoding',False))
 if 'ue_tx_observer' in m:
  from ue_tx_observer import live as observer_live
  observed['tx_observer']=observer_live(root,work,m,raw,pid)
 if 'tdd_profile' in m:
  from nr_tdd_profile import verify_received
  observed['tdd_received']=verify_received(raw,m['tdd_profile'])
 assert ticks(proc)==start and ident(log.stat())==ident(st)
 return {'state_verified':True,'case':work.name,'role':'ue','binding':m['ul_mcs_table'],'identity':proof['identity'],'log_identity':ident(st),
         'prefix_bytes':len(raw),'prefix_sha256':hashlib.sha256(raw).hexdigest(),'observed':observed,'final_required':True}
def ue_final(root,work,m,live):
 assert live['state_verified'] is True and live['case']==work.name and live['role']=='ue'
 assert live['binding']==m['ul_mcs_table']==bind(root,work,m)
 identity=live['identity'];proc=Path('/proc')/str(identity['pid'])
 assert not proc.exists() or ticks(proc)!=identity['start_ticks'],'Same UE generation still alive'
 log=work/'radio.log';assert not log.is_symlink()
 with log.open('rb') as f:
  st=os.fstat(f.fileno());assert ident(st)==live['log_identity'] and st.st_size<=MAX_LOG;raw=f.read(st.st_size)
 assert len(raw)>=live['prefix_bytes'] and hashlib.sha256(raw[:live['prefix_bytes']]).hexdigest()==live['prefix_sha256']
 observed=ue_rrc(raw,m['experiment_options'].get('ul_transform_precoding',False))
 if 'ue_tx_observer' in m:
  from ue_tx_observer import final as observer_final
  observed['tx_observer']=observer_final(root,work,m,raw,live['observed']['tx_observer'])
 if 'tdd_profile' in m:
  from nr_tdd_profile import verify_received
  observed['tdd_received']=verify_received(raw,m['tdd_profile'])
 return {'verified':True,'phase':'after_stop','case':work.name,'role':'ue','same_generation_stopped':True,'log_prefix_verified':True,'binding':live['binding'],'observed':observed,'log_sha256':hashlib.sha256(raw).hexdigest()}
def main():
 p=argparse.ArgumentParser();p.add_argument('case');p.add_argument('--final-only',action='store_true');a=p.parse_args()
 assert re.fullmatch('[A-Za-z0-9_-]+',a.case);root=ROOTS['ue'];work=root/'private'/a.case;m=json.loads((work/'manifest.json').read_text())
 if a.final_only:
  result=ue_final(root,work,m,json.loads((work/'ul-table-verification.json').read_text()));name='ul-table-final.json'
 else:result=ue_live(root,work,m);name='ul-table-verification.json'
 (work/name).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
if __name__=='__main__':main()
