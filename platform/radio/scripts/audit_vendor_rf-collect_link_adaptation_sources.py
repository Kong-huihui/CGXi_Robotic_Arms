"""Read-only actual gNB/supplier MCS sources and configuration; no ownUE session."""
from pathlib import Path
import sys,json,base64,hashlib,datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect,credentials
paths=['openair2/GNB_APP/MACRLC_nr_paramdef.h','openair2/GNB_APP/gnb_config.c',
 'openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_primitives.c','openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_dlsch.c',
 'openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_dlsch_default_policies.c','openair2/LAYER2/NR_MAC_gNB/main.c',
 'openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_uci.c','openair2/LAYER2/NR_MAC_gNB/nr_mac_gNB.h',
 'common/utils/nr/nr_common.c','common/utils/nr/nr_common.h',
 'openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c']
for role,root,config in [('vendor_gnb','/home/oi/lfq/oiwireless-ran-agent','targets/PROJECTS/GENERIC-NR-5GC/CONF/oiwireless.gnb.sa.band78.273PRB.dpdk.conf'),
 ('gnb','/home/yuzhuo/fix_oran/hardware_migration_20261113/ran','../private/stride139/run.conf')]:
 code='''import pathlib,base64,json
root=pathlib.Path(ROOT)
print(json.dumps({'files':{p:base64.b64encode((root/p).read_bytes()).decode()if(root/p).exists()else None for p in PATHS},'config':base64.b64encode((root/CONFIG).read_bytes()).decode()}))
'''.replace('ROOT',repr(root)).replace('PATHS',repr(paths)).replace('CONFIG',repr(config))
 c=connect(role)
 try:
  cmd="python3 -c 'import base64;exec(base64.b64decode(\""+base64.b64encode(code.encode()).decode()+"\"))'"
  if role=='gnb':cmd="sudo -S -p '' "+cmd
  si,so,se=c.exec_command(cmd,timeout=20)
  if role=='gnb':si.write(credentials()[role][2]+'\n');si.flush()
  raw=so.read().decode();err=se.read().decode();rc=so.channel.recv_exit_status();assert rc==0,(rc,err)
 finally:c.close()
 data=json.loads(raw);out=Path(__file__).with_name('link_adaptation_'+role);out.mkdir(exist_ok=True);manifest={}
 for rel,encoded in data['files'].items():
  if encoded is None:manifest[rel]={'missing':True};continue
  b=base64.b64decode(encoded);p=out/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
  manifest[rel]={'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest()}
 cfg=base64.b64decode(data['config']);private=Path(__file__).resolve().parents[1]/'private_snapshots/bearer_audit';(private/('link-'+role+'.conf')).write_bytes(cfg)
 report={'role':role,'collected_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'source_root':root,'read_only':True,'config_sha256':hashlib.sha256(cfg).hexdigest(),'files':manifest}
 (out/'manifest.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
 print(json.dumps({'role':role,'files':len(manifest),'config_sha256':report['config_sha256']}))
