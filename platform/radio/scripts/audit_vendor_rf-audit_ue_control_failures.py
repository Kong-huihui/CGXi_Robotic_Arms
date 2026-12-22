"""Summarize cached UE control progress without exposing raw radio credentials."""
from pathlib import Path
import json,re
base=Path(__file__).resolve().parents[1]
out={}
for root in sorted((base/'private_snapshots'/'recent').iterdir()):
 p=root/'ue'/'radio.log'
 if not p.exists(): continue
 text=p.read_text(errors='replace')
 replies=[tuple(map(int,m.groups())) for m in re.finditer(r'ctrl_recv:.*?freq=(\d+),(\d+);',text)]
 wait=[tuple(map(int,m.groups())) for m in re.finditer(r'waitCnt = (\d+), send cnt=(\d+),(\d+); recv cnt (\d+)',text)]
 tunes=[tuple(map(int,m.groups())) for m in re.finditer(r'1freq = (\d+) (\d+)',text)]
 cfo=[int(x) for x in re.findall(r'Got synch:.*?carrier off (-?\d+) Hz',text)]
 out[root.name]={'valid_printed_control_reply_count':len(replies),'first_readback_Hz':replies[0] if replies else None,'last_readback_Hz':replies[-1] if replies else None,'requested_retune_Hz':tunes,'detected_CFO_Hz':cfo,'wait_log_count':len(wait),'last_wait':dict(zip(['wait_ticks','queued','sent','received'],wait[-1])) if wait else None,'warning':'Request log is not hardware confirmation; readback absent or stalled queue makes this run an uncontrolled RF-state comparison.' if wait and (not replies or wait[-1][3]<wait[-1][2]) else None}
(base/'audit_vendor_rf'/'ue_control_progress_summary.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in out.items() if k in ['bbr120','floor121','refue122','bbp4123','cqe124','split126']},indent=2))
