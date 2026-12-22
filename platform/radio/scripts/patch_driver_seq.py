from pathlib import Path
import hashlib, json
r=Path(__file__).resolve().parents[1]
p=r/'driver-source/dpdkrf_lib.c'
original=p.read_bytes()
s=original.decode().replace('\r\n','\n').replace('\r','')
old='static struct rte_mbuf *dpdk_dataPack(struct ST_DEV_CFG *host, int32_t **buf, int ctrlFlag, int seqN)'
assert old in s
backup=r/'backup/dpdkrf_lib.before-seq64.c'
if not backup.exists(): backup.write_bytes(original)
s=s.replace(old,old.replace('int seqN','uint64_t seqN'))
p.write_text(s)
print(json.dumps({'before_sha256':hashlib.sha256(original).hexdigest(),'fix':'Preserve 48-bit FPGA sequence number across packet builder call; avoid signed 32-bit truncation'}))
