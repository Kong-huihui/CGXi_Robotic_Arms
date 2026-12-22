from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
source=ROOT/'audit_validity_20261114/ue_iq_capture_current.c'
text=source.read_text()
def replace(old,new):
    global text
    assert text.count(old)==1,old
    text=text.replace(old,new,1)
replace('#include "iq_probe_plan.h"','#include "iq_probe_plan.h"\n#include "raw_mbuf_evidence.h"')
replace(' if(argc==2&&!strcmp(argv[1],"--self-test"))return selftest();',' if(argc==2&&!strcmp(argv[1],"--self-test"))return selftest();\n if(argc==2&&!strcmp(argv[1],"--self-test-mbuf"))return mbe_selftest();\n bool raw_mbuf=argc>4&&!strcmp(argv[3],"--raw-mbuf-evidence");\n int separator=raw_mbuf?4:3;')
replace(' if(argc<5||strcmp(argv[1],"--rf-plan")||strcmp(argv[3],"--")) {',' if(argc<separator+2||strcmp(argv[1],"--rf-plan")||strcmp(argv[separator],"--")) {')
replace('usage: capture --rf-plan FIXED_NAME -- EAL_ARGS','usage: capture --rf-plan FIXED_NAME [--raw-mbuf-evidence] -- EAL_ARGS')
replace(' uint64_t categories[UE_RXGEN_CATEGORIES]={0};',' uint64_t categories[UE_RXGEN_CATEGORIES]={0};\n mbe_prepare(raw_mbuf);')
replace(' argv[3]=argv[0];if(rte_eal_init(argc-3,argv+3)<0)return 67;',' argv[separator]=argv[0];if(rte_eal_init(argc-separator,argv+separator)<0)return 67;')
replace(' if(!ue_rxgen_enabled)return 71;',' if(!ue_rxgen_enabled)return 71;\n if(mbe_install())return 80;')
replace(' struct rte_eth_stats before[2],after[2];',' mbe_arm(firstq);\n struct rte_eth_stats before[2],after[2];')
replace(' double duration=now()-started;',' double duration=now()-started;\n mbe_disarm();')
replace(' FILE *meta=fopen("capture.json","wx");if(!meta)return 78;',' if(mbe_dump(data,&valid[0][0],firstq))return 81;\n FILE *meta=fopen("capture.json","wx");if(!meta)return 78;')
target=HERE/'ue_iq_capture_mbuf.c';target.write_text(text,encoding='utf-8',newline='\n')
record={'source':str(source.relative_to(ROOT)),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
 'candidate_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'header_sha256':hashlib.sha256((HERE/'raw_mbuf_evidence.h').read_bytes()).hexdigest(),
 'status':'Independent source only; no RF, no production lower modification','flag':'--raw-mbuf-evidence','default':'off in new binary; original binary/source unchanged',
 'samples':'8 fixed absolute q spanning start/32-packet block/1280-packet ring boundaries',
 'callback':'Pass-through count and mbuf pointers, copy only selected frames, no allocation/IO/hash',
 'remaining':'Full scratch compile/selftest and optional synthetic chained-mbuf/serialization tests pending'}
(HERE/'preview.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8');print(json.dumps(record))
