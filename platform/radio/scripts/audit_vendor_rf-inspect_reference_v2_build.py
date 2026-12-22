import json
from deploy_reference_reliable_v2_isolated import remote,G,NAME
code='''from pathlib import Path
import json
r=Path(ROOT)/'reference-current-io'
s=r/(NAME+'-source-input');o=r/NAME
paths=[s/'build-wrapper.stdout',s/'build-wrapper.stderr',o/'compile.stderr',o/'link.stderr',o/'abi.stderr',o/'result.json']
print(json.dumps({str(p.relative_to(r)):p.read_text()for p in paths if p.exists()}))
'''.replace('ROOT',repr(G)).replace('NAME',repr(NAME))
print(json.dumps(remote('gnb',code),indent=2))
