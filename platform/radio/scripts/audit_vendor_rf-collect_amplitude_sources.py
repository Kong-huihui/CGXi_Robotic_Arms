"""Read only idle supplier source; do not touch own UE or execute radio."""
from pathlib import Path
import argparse, hashlib, json, sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect

ap=argparse.ArgumentParser();ap.add_argument('--role',choices=['vendor_gnb','vendor_ue'],default='vendor_gnb');args=ap.parse_args()
paths = [
 'openair2/GNB_APP/L1_nr_paramdef.h',
 'openair1/PHY/NR_TRANSPORT/nr_pss.c',
 'openair1/PHY/NR_TRANSPORT/nr_sss.c',
 'openair1/PHY/NR_TRANSPORT/nr_pbch.c',
 'openair1/PHY/NR_TRANSPORT/nr_dlsch.c',
 'openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_demodulation.c',
 'openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_llr_computation.c',
 'openair1/PHY/NR_UE_ESTIMATION/nr_dl_channel_estimation.c',
 'openair1/PHY/MODULATION/ofdm_mod.c',
 'openair1/PHY/TOOLS/oai_dfts.c',
 'executables/nr-uesoftmodem.h',
 'executables/nr-uesoftmodem.c',
 'openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c',
 'openair1/PHY/NR_REFSIG/nr_dmrs_rx.c',
 'openair1/PHY/TOOLS/tools_defs.h',
 'openair1/PHY/nr_phy_common/src/nr_phy_common.c',
 'openair1/PHY/nr_phy_common/inc/nr_phy_common.h',
 'openair1/PHY/sse_intrin.h',
 'common/platform_types.h',
]
out=Path(__file__).with_name('amplitude_source_'+args.role);out.mkdir(exist_ok=True)
root='/home/oi/lfq/'+('oiwireless-ran-agent/' if args.role=='vendor_gnb' else 'oi-wireless-ran/')
client=connect(args.role)
manifest={}
try:
 sftp=client.open_sftp()
 for rel in paths:
  try:
   with sftp.open(root+rel,'rb') as f: data=f.read()
   target=out/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
   manifest[rel]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
  except FileNotFoundError: manifest[rel]={'missing':True}
finally: client.close()
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps(manifest,indent=2))
