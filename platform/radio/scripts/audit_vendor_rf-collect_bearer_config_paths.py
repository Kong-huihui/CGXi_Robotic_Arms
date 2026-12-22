"""Read-only own gNB source lookup; no own UE SSH or radio execution."""
from pathlib import Path
import base64,json,hashlib,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect,credentials
script=r'''import pathlib,re,json,base64
root=pathlib.Path('/home/yuzhuo/fix_oran/hardware_migration_20261113/ran')
selected=set(root.glob('openair2/**/RRC_nr_paramsvalues.h'))
for rel in ['openair2/GNB_APP/RRC_nr_paramsvalues.h','openair2/LAYER2/nr_pdcp/nr_pdcp_asn1_utils.h','openair2/LAYER2/nr_pdcp/asn1_utils.c','common/utils/LOG/log.c','common/utils/LOG/log.h','openair2/LAYER2/nr_pdcp/nr_pdcp_configuration.h','openair2/LAYER2/nr_rlc/nr_rlc_configuration.h']:
 selected.add(root/rel)
for rel in ['openair2/RRC/NR','openair2/RRC/NR_UE','openair2/LAYER2/nr_pdcp']:
 for p in (root/rel).glob('*'):
  if p.suffix in ['.c','.h','.cpp','.cc'] and re.search(r'reorderingTimer|t_Reordering|asn1_xer_print|xer_fprint|decode_t_reordering',p.read_text(errors='replace')):selected.add(p)
selected.add(root/'common/utils/time_manager/time_manager.c')
print(json.dumps({str(p.relative_to(root)):base64.b64encode(p.read_bytes()).decode()for p in selected}))
'''
c=connect('gnb')
try:
 command="sudo -S -p '' python3 -c 'import base64;exec(base64.b64decode(\""+base64.b64encode(script.encode()).decode()+"\"))'"
 si,so,se=c.exec_command(command,timeout=20);si.write(credentials()['gnb'][2]+'\n');si.flush()
 raw=so.read().decode();err=se.read().decode();rc=so.channel.recv_exit_status();assert rc==0,(rc,err)
finally:c.close()
out=Path(__file__).with_name('bearer_config_source_gnb');out.mkdir(exist_ok=True);manifest={}
for rel,b64 in json.loads(raw).items():
 data=base64.b64decode(b64);p=out/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
 manifest[rel]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps({'read_only':True,'files':len(manifest),'bytes':sum(v['bytes']for v in manifest.values())}))
