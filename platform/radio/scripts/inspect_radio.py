from pathlib import Path
import re,sys,json
r=Path(__file__).resolve().parents[1]/'private'/sys.argv[1]
s=(r/'radio.log').read_text(errors='replace')
# Never print raw authentication data or permanent subscriber identities.
terms=r'DPDK|dpdk|EAL:|mlx5|ixgbe|error|Error|failed|Failed|Assertion|assertion|[Ss]ync|[Ss]uccess|RRC|PDU|RA procedure|PRACH|RNTI|dlsch_rounds|ulsch_rounds|BLER|RSRP|freq|ctrl_recv|log rx|No supported|No Supported|CPU|thread|samples|sample_rate|rate|Bandwidth'
lines=[]
for line in s.splitlines():
 if re.search(r'(?i)imsi|supi|suci|\bk[ _-]?amf\b|\bk[ _-]?gnb\b|key|auth|opc|milenage|random|rand\b|res\*|xres',line): continue
 if re.search(terms,line):
  line=re.sub(r'\b[0-9a-fA-F]{24,}\b','[HEX REDACTED]',line)
  line=re.sub(r'\b\d{14,16}\b','[ID REDACTED]',line)
  lines.append(line)
print('\n'.join(lines[-80:]))
if (r/'session.json').exists(): print((r/'session.json').read_text())
