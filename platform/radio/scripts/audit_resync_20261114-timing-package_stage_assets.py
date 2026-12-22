"""Local manifest assembly after source/guard review; no network."""
from pathlib import Path
import hashlib,json
from deploy_resync_authorized import NAMES
base=Path(__file__).resolve().parent
d={'status':'prepared_not_uploaded','candidate_source_sha256':'90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461',
   'assets':{n:hashlib.sha256((base/n).read_bytes()).hexdigest() for n in NAMES},
   'requires':'Explicit root-agent maintenance authorization before --execute','RF_started':False}
(base/'deployment-assets.json').write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(d,indent=2))
