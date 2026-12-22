"""Read historical RF/iperf commands with cwd tracking; output only allowlisted fields."""
from pathlib import Path
import json,re,shlex,posixpath,hashlib,os
allowed={'-O','-C','-r','--numerology','--ssb','--ue-rxgain','--ue-txgain','--thread-pool','--band','--ue-nb-ant-tx','--ue-nb-ant-rx','--cont-fo-comp','--num-ul-actors','--num-dl-actors','--uecap_file','--loader.oai_device.shlibpath','--usrp-args','-a','-p','-P','-b','-t','-i','-B','-c','--log_config.global_log_options','--log_config.phy_log_level'}
switches={'--continuous-tx','--ue-fo-compensation','--ue-no-L2-connect','--phy-test','-R','-u','-s','--agc','--rfsim'}
def path_join(cwd,p,home):
 p=p.replace('$HOME',home).replace('${HOME}',home)
 if p.startswith('~'):p=home+p[1:]
 return posixpath.normpath(p if p.startswith('/') else cwd+'/'+p)
records=[]
for p in [Path('/home/oi/.bash_history'),Path('/home/oi/.zsh_history'),Path('/root/.bash_history'),Path('/root/.zsh_history')]:
 if not p.is_file():continue
 home=str(p.parent);cwd=home;previous=None;timestamp=None
 for index,line in enumerate(p.read_text(errors='replace').splitlines(),1):
  if re.fullmatch(r'#[0-9]{10}',line): timestamp=int(line[1:]);continue
  try:t=shlex.split(line)
  except ValueError:continue
  if not t:continue
  if t[0]=='cd':
   target=t[1] if len(t)>=2 else home
   if target=='-': cwd,previous=previous,cwd
   elif target.startswith(('/','~','$HOME','${HOME}')) or cwd:
    candidate=path_join(cwd or home,target,home)
    if Path(candidate).is_dir(): previous,cwd=cwd,candidate
    else: cwd=None
  radio=next((i for i,x in enumerate(t) if re.search(r'(^|/)nr-(?:ue)?softmodem$',x)),None)
  perf=next((i for i,x in enumerate(t) if re.search(r'(^|/)iperf3?$',x)),None)
  if radio is None and perf is None:continue
  n=radio if radio is not None else perf
  item={'history':str(p),'line':index,'timestamp_if_recorded':timestamp,'inferred_cwd':cwd,'cwd_warning':'history may combine multiple shells; this is not runtime cwd proof','executable':t[n],'kind':'radio' if radio is not None else 'iperf'}
  for i,x in enumerate(t[n+1:],n+1):
   if x in allowed and i+1<len(t):item[x]=t[i+1]
   if x in switches:item[x]=True
  records.append(item)
print(json.dumps({'history_commands':records},ensure_ascii=False,indent=2))
