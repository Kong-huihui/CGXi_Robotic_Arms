"""Extract only radio launch parameters; never print complete shell history."""
from pathlib import Path
import shlex,re,json
allowed={'-O','-C','-r','--numerology','--ssb','--ue-rxgain','--ue-txgain','--thread-pool','--band','--ue-nb-ant-tx','--ue-nb-ant-rx'}
records=[]
for f in [Path.home()/'.bash_history',Path.home()/'.zsh_history']:
 if not f.exists(): continue
 for line in f.read_text(errors='replace').splitlines():
  if not re.search(r'\bnr-(?:ue)?softmodem\b',line):continue
  try:tokens=shlex.split(line)
  except ValueError:continue
  item={}
  for i,t in enumerate(tokens):
   if t.endswith('/nr-softmodem') or t.endswith('/nr-uesoftmodem'): item['executable']=t
   if t in allowed and i+1<len(tokens):item[t]=tokens[i+1]
   if t in ('--continuous-tx','--ue-fo-compensation','--ue-no-L2-connect','--phy-test'):item[t]=True
  if item and item not in records:records.append(item)
print(json.dumps(records[-15:],ensure_ascii=False,indent=2))
