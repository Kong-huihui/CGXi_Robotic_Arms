"""Bind a reversible build to the actual installed UE helper and registry revisions."""
import hashlib,json
from pathlib import Path
from prepare_build import A,OLD,REMOTE,emit,replace

source=(OLD/'prepare_install.py').read_text()
start=source.index("  if rel.startswith('scripts/'):")
end=source.index('finally:sf.close()',start)
source=source[:start]+'''  assert hashlib.sha256(before[rel]).hexdigest()==b['protected'][R+'/'+rel]['sha256'],rel
'''+source[end:]
source=replace(source,"raw=(W/n).read_bytes().replace(b'\\r\\n',b'\\n')","raw=before['scripts/'+n]")
source=replace(source,"after['scripts/'+n]=raw","""if n=='ue_sync_iq_gain.py':
  raw=raw.replace(b'Sync-private-copy integer gain only; unchanged business RX1, detection thresholds and CRC',b'Private-copy scaling and native blind acquisition; CRC verified by nr_pbch_decode')
 after['scripts/'+n]=raw""")
emit('prepare_install.py',source)
runner=replace((OLD/'run_install.py').read_text(),'/home/kong/fix_oran/hardware_migration_20261113/private/sync-headroom-20261119',REMOTE)
start=runner.index(" for p in (A/'assets/scripts').glob")
end=runner.index("finally:c.close()",start)
runner=runner[:start]+" print('Installed registered blind UE receiver; RF is off')\n"+runner[end:]
emit('run_install.py',runner)
b=json.loads((A/'built-manifest.json').read_bytes())
emit('compilation-summary.json',json.dumps({k:v for k,v in b.items() if k not in ('commands','protected')},indent=2)+'\n')
