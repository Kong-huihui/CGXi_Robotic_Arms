"""Read-only native supplier initialization disassembly; no RF calls."""
from pathlib import Path
import argparse,base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
p=argparse.ArgumentParser();p.add_argument('role',choices=['vendor_gnb','vendor_ue']);a=p.parse_args()
root='/home/oi/lfq/'+('oiwireless-ran-agent' if a.role=='vendor_gnb' else 'oi-wireless-ran')
script=r'''
import pathlib,subprocess,json,hashlib
adapter=ROOT+'/cmake_targets/ran_build/build/liboai_dpdkrfdevif.so'
lower='/usr/local/lib/libdpdkrf.so'
out={}
for f,symbols in [(adapter,['trx_dpdkrf_start','trx_dpdkrf_set_gains','trx_dpdkrf_set_freq']), (lower,['dpdk_device_start','trx_dpdkrf_gainRx','trx_dpdkrf_gainTx','trx_dpdkrf_setFreq','setCtrlGainRx','setCtrlGainTx','ctrl_setAttRx','ctrl_setAttTx'])]:
 result={'sha256':hashlib.sha256(pathlib.Path(f).read_bytes()).hexdigest(),'symbols':{}}
 for symbol in symbols:
  p=subprocess.run(['objdump','-d','-Mintel','--disassemble='+symbol,f],capture_output=True,text=True,check=True)
  result['symbols'][symbol]=p.stdout
 out[f]=result
print(json.dumps(out))
'''.replace('ROOT',repr(root))
encoded=base64.b64encode(script.encode()).decode()
r=run(a.role,"python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=45)
assert r.get('exit')==0,r
d=json.loads(r['stdout']);Path(__file__).with_name(a.role+'_native_rf_init.json').write_text(json.dumps(d,indent=2),encoding='utf-8')
print(a.role,'read-only native initialization collected')
