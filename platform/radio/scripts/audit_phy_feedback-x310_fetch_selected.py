"""Fetch bounded historical evidence via read-only gNB SFTP."""
import hashlib,json,sys
from pathlib import Path,PurePosixPath
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import remote_ops
DEST=ROOT/'private_snapshots/x310_resources'
nav=json.loads((DEST/'navigation.json').read_text(encoding='utf8'))
allfiles=[x for rows in nav['listing'].values() for x in rows if not x.get('directory')]
selected=[]
for x in allfiles:
    p=PurePosixPath(x['path']);base=p.name
    take=('/capacity/' in str(p) and base in ['CAPACITY_AND_STANDARDS.txt','AHEAD12_K7_UPDATE.txt','calculate_capacity.py','tbs_reference.c','secure_config_snapshot.json','capacity.csv'])
    take|=base in ['ALL_MEASUREMENTS.json','ALL_MEASUREMENTS.csv']
    take|='own_100m_20261108/evidence/' in str(p) and base=='measurement_summary.json'
    take|=any('/evidence/'+n+'/' in str(p) for n in ['secure_paper_dl_ahead12_k7','secure_paper_dl_ahead12_k7_tcp_dl','secure_paper_dl_ahead12_k7_prestop']) and base in ['gnb_config.conf','parameters.json','gnb_launch.txt','ue_launch.txt','client.json','server.json','measurement_summary.json','route.txt','gnb_metrics.txt','ue_metrics.txt','gnb_artifacts.json','ue_artifacts.json','gnb_security.json','ue_security.json','measure_link.py']
    if take and x['bytes']<2000000:selected.append(x)
extra=DEST/'selected_extra_paths.json'
if extra.exists():
    wanted=set(json.loads(extra.read_text(encoding='utf8')))
    selected += [x for x in allfiles if x['path'] in wanted and x not in selected]
client=remote_ops.connect('gnb');saved=[]
try:
    sftp=client.open_sftp()
    for x in selected:
        relative=PurePosixPath(x['path']).relative_to('/home/yuzhuo/fix_oran')
        destination=DEST/'raw'/str(relative)
        if not destination.exists():
            with sftp.open(x['path'],'rb') as f:data=f.read()
            destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(data)
        else:data=destination.read_bytes()
        saved.append({'remote_path':x['path'],'local_path':str(destination.relative_to(ROOT)),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
finally:client.close()
(DEST/'selected_manifest.json').write_text(json.dumps(saved,indent=2)+'\n',encoding='utf8')
print(json.dumps({'files':len(saved),'bytes':sum(x['bytes']for x in saved)}))
