"""Read-only targeted own/supplier gNB coding sources; no production mutation."""
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import remote_ops

OUT = Path(__file__).resolve().parent / 'coding_boundary_audit'
roots = {'gnb': '/home/yuzhuo/fix_oran/hardware_migration_20261113/ran',
         'vendor_gnb': '/home/oi/lfq/oiwireless-ran-agent'}
manifest = {}
for role, root in roots.items():
    client = remote_ops.connect(role)
    try:
        source = '''from pathlib import Path
import json
r=Path(ROOT)
paths=[]
for base in ['openair1/PHY/CODING','openair1/PHY/NR_TRANSPORT','openair2/LAYER2/NR_MAC_gNB']:
 for p in (r/base).rglob('*'):
  if not p.is_file() or p.suffix not in ('.c','.h','.cpp'): continue
  n=p.name
  if (n in ('nr_segmentation.c','nr_dlsch_coding.c','coding_defs.h','coding_extern.h','nrLDPC_defs.h','nrLDPC_extern.h','nrLDPC_coding_segment_encoder.c','nrLDPC_coding_segment_decoder.c','nr_rate_matching.c','nr_rate_matching.h','nrLDPC_coding_interface.h','gNB_scheduler_bch.c') or n.startswith('nr_dlsch')
      or ('nrLDPC_encoder' in str(p) and '/generator' not in str(p) and p.stat().st_size<120000)):
   paths.append(str(p.relative_to(r)))
print(json.dumps(sorted(paths)))
'''.replace('ROOT', repr(root))
        _, so, se = client.exec_command("python3 - <<'PY'\n"+source+"\nPY", timeout=30)
        listing, err = so.read(), se.read().decode()
        code = so.channel.recv_exit_status()
        if code:
            manifest[role] = {'exit': code, 'error': err}
            continue
        paths = json.loads(listing)
        sftp = client.open_sftp()
        files = {}
        for rel in paths:
            try:
                with sftp.file(root+'/'+rel, 'rb') as f:
                    data = f.read()
                p = OUT/role/rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
                files[rel] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
            except Exception as e:
                files[rel] = {'error': type(e).__name__+': '+str(e)}
        manifest[role] = {'root': root, 'files': files}
        sftp.close()
    finally:
        client.close()
OUT.mkdir(exist_ok=True)
(OUT/'source-manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
print(json.dumps({k:{'files':len(v.get('files',{})), 'errors':[p for p,x in v.get('files',{}).items() if 'error' in x]} for k,v in manifest.items()}, indent=2))
