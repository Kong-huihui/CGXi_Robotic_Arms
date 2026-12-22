"""Read-only bearer comparison. Explicitly excludes the busy own UE host."""
from pathlib import Path
import argparse, base64, hashlib, json, sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect, credentials

ap=argparse.ArgumentParser();ap.add_argument('role',choices=['gnb','vendor_gnb','vendor_ue']);args=ap.parse_args()
roots={'gnb':'/home/yuzhuo/fix_oran/hardware_migration_20261113/ran',
       'vendor_gnb':'/home/oi/lfq/oiwireless-ran-agent','vendor_ue':'/home/oi/lfq/oi-wireless-ran'}
paths=['openair2/GNB_APP/gnb_paramdef.h','openair2/GNB_APP/gnb_config.c',
       'openair2/RRC/NR/rrc_gNB_radio_bearers.c','openair2/LAYER2/NR_MAC_gNB/nr_radio_config.c',
       'openair2/LAYER2/nr_pdcp/nr_pdcp_entity.c','openair2/LAYER2/nr_pdcp/nr_pdcp_oai_api.c',
       'openair2/LAYER2/nr_pdcp/nr_pdcp_timer_thread.c','openair2/LAYER2/nr_pdcp/nr_pdcp_entity.h',
       'openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c','openair2/LAYER2/nr_rlc/nr_rlc_oai_api.c',
       'openair2/SDAP/nr_sdap/nr_sdap.c','openair2/SDAP/nr_sdap/nr_sdap_entity.c',
       'openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c','openair2/LAYER2/NR_MAC_UE/config_ue.c',
       'openair2/LAYER2/NR_MAC_UE/nr_ue_scheduler.c']
config='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/trace132/run.conf' if args.role=='gnb' else roots[args.role]+'/targets/PROJECTS/GENERIC-NR-5GC/CONF/oiwireless.gnb.sa.band78.273PRB.dpdk.conf'
script='''import pathlib,json,base64
root=pathlib.Path(ROOT)
res={}
for rel in PATHS:
 p=root/rel
 res[rel]=base64.b64encode(p.read_bytes()).decode() if p.exists() else None
print(json.dumps({'files':res,'config':base64.b64encode(pathlib.Path(CONFIG).read_bytes()).decode()}))
'''.replace('ROOT',repr(roots[args.role])).replace('PATHS',repr(paths)).replace('CONFIG',repr(config))
client=connect(args.role)
try:
 command="python3 -c 'import base64;exec(base64.b64decode(\""+base64.b64encode(script.encode()).decode()+"\"))'"
 if args.role=='gnb':command="sudo -S -p '' "+command
 stdin,stdout,stderr=client.exec_command(command,timeout=30)
 if args.role=='gnb':stdin.write(credentials()[args.role][2]+'\n');stdin.flush()
 result=stdout.read().decode();err=stderr.read().decode();rc=stdout.channel.recv_exit_status()
 assert rc==0,(rc,err)
 data=json.loads(result)
finally:client.close()
out=Path(__file__).with_name('bearer_source_'+args.role);out.mkdir(exist_ok=True)
manifest={}
for rel,b64 in data['files'].items():
 if b64 is None:manifest[rel]={'missing':True};continue
 content=base64.b64decode(b64);target=out/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(content)
 manifest[rel]={'bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()}
cfg=base64.b64decode(data['config'])
priv=Path(__file__).resolve().parents[1]/'private_snapshots'/'bearer_audit';priv.mkdir(exist_ok=True)
(priv/(args.role+'-config.conf')).write_bytes(cfg)
(out/'manifest.json').write_text(json.dumps({'source_root':roots[args.role],'read_only':True,'files':manifest,'config_source':config,'config_sha256':hashlib.sha256(cfg).hexdigest()},indent=2),encoding='utf-8')
print(json.dumps({'role':args.role,'files':len(manifest),'bytes':sum(v.get('bytes',0)for v in manifest.values()),'config_sha256':hashlib.sha256(cfg).hexdigest()}))
