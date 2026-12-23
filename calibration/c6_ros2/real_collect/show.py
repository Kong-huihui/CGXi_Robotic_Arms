import json,sys,uuid,os
from pathlib import Path
root=Path(os.environ['DATA'])
mode,folder,n,label,message,detail=sys.argv[1:]
st=dict(mode=mode,folder=folder,count=int(n),label=label,message=message,detail=detail,nonce=uuid.uuid4().hex)
p=root/'panel.tmp'
p.write_text(json.dumps(st,ensure_ascii=False))
p.replace(root/'panel.json')
