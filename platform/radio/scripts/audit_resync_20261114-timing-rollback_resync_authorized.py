"""Exact reviewed UE resync rollback. Default local plan; --execute needs root RF-off authorization."""
from pathlib import Path
import argparse,json
from deploy_resync_authorized import BASE,remote_ops,remote_json
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');a=p.parse_args()
record=json.loads((BASE/'deployment-result.json').read_text(encoding='utf-8'))
command=record['rollback_command']
expected='sudo -n python3 -B /home/kong/fix_oran/hardware_migration_20261113/control/resync_assets_1794644169053328700/stage_resync_candidate.py --rollback /home/kong/fix_oran/hardware_migration_20261113/backups/ue-cell-search-20261114T081852 --execute'
assert command==expected
if not a.execute:print(json.dumps({'mode':'plan','command':command,'RF_started':False}))
else:
 c=remote_ops.connect('ue')
 try:
  r=remote_json(c,command)
  (BASE/'rollback-result.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8',newline='\n')
  assert r['exit']==0,'Strict rollback blocked; inspect receipt without bypass'
  state=r['result'];assert state['status']=='rolled_back_exact'
  assert state['before']['/home/kong/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/nr-uesoftmodem']['sha256']=='5e62a5a6f8669898d5b2b093d48971fd2463351026aa70741eaed0bfad18f5a7'
  print(json.dumps({'status':state['status'],'restored_main':'5e62a5a6f8669898d5b2b093d48971fd2463351026aa70741eaed0bfad18f5a7','restored_source':'30c6d15d28b1bb1a5264b652573633ef3d0492320e1049c655296253a492e8e7','protected_unchanged':len(state['protected']),'other_source_unchanged':len(state['source_hashes']),'RF_started':False},indent=2))
 finally:c.close()
