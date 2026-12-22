"""Exact guarded local transformation of current gNB adapter; default RF off."""
from pathlib import Path
import difflib
import hashlib
import json

HERE=Path(__file__).resolve().parent
source=(HERE/'baseline/dpdkrf_oai.c').read_bytes()
assert hashlib.sha256(source).hexdigest()=='7e03a723e60af5c730bf3e602e0ec4c08e82dcd696026824f25fe2075ca3a1a3'
text=source.decode()
replacements=[
 ('#define SAMPLE_PER_PACKAGE 960', '#include "gnb_rx_capture.h"\n#define SAMPLE_PER_PACKAGE 960'),
 ('      *ptimestamp = relative;', '      grc_record_read((const int16_t *)buff1[0], rr, cc, *ptimestamp, relative);\n      *ptimestamp = relative;'),
 ('int device_init(openair0_device_t *device, openair0_config_t *openair0_cfg) {',
  'int device_init(openair0_device_t *device, openair0_config_t *openair0_cfg) {\n'
  '    AssertFatal(grc_initialize(openair0_cfg->sample_rate, openair0_cfg->rx_num_channels, openair0_cfg->tx_num_channels,\n'
  '                               openair0_cfg->rx_freq[0], openair0_cfg->tx_freq[0]) == 0,\n'
  '                "Invalid or unavailable private gNB RX capture configuration\\n");'),
]
for old,new in replacements:
    assert text.count(old)==1,(old,text.count(old))
    text=text.replace(old,new)
(HERE/'dpdkrf_oai.c').write_text(text,encoding='utf-8',newline='\n')
(HERE/'capture.patch').write_text(''.join(difflib.unified_diff(source.decode().splitlines(True),text.splitlines(True),
  fromfile='a/radio/DPDKRF/dpdkrf_oai.c',tofile='b/radio/DPDKRF/dpdkrf_oai.c')),encoding='utf-8',newline='\n')
manifest={'schema':1,'scope':'Private gNB adapter only; no production install/RF',
 'source_before_sha256':hashlib.sha256(source).hexdigest(),
 'files':{n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in ['dpdkrf_oai.c','gnb_rx_capture.h','capture.patch']},
 'default':'OFF when DPDKRF_GNB_RX_CAPTURE unset; no additional buffers/threads/I/O',
 'enabled_env':{'DPDKRF_GNB_RX_CAPTURE':'1','DPDKRF_GNB_RX_CAPTURE_DIR':'existing case directory under migration/private/'},
 'capture':{'sample_rate':122880000,'start_relative':3072000000,'nsamps':4915200,'bytes':19660800,
 'records':80,'nsamps_per_read':61440,'channels':1,'data_file':'gnb-rx-40ms.iq16','metadata_file':'gnb-rx-40ms.json'},
 'validity':'Timestamp/read continuity only; not NIC packet generation/freshness or RF air-time proof',
 'export':'atexit after bounded trial; incomplete/forced-kill/missing export is invalid'}
(HERE/'candidate-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
print(json.dumps(manifest,indent=2))
