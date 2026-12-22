"""Prepare local guarded-build helpers; never invokes the remote helpers."""
from pathlib import Path
import hashlib,json
ROOT=Path(__file__).resolve().parent
PREV=ROOT.parent/'mbuf_reuse'
manifest=json.loads((ROOT/'manifest.json').read_text())
s=(PREV/'readonly_syntax_check.py').read_text(encoding='utf-8')
s=s.replace('vendor_rf_rx_mbuf_reuse.h','vendor_rf_tx_zero_cache.h')
s=s.replace('988c7b4b6c3493a7501173a0eeafd3d8e65631683fde230a59a1ffc6a2629545',manifest['baseline_source_sha256'])
s=s.replace("'-fsyntax-only','-x','c','-'","'-c','-o','/dev/null','-x','c','-'")
s=s.replace('fsyntax-only stdin; no files/objects/link outputs or RF','full TU compile stdin to /dev/null; no persistent outputs or RF')
s=s.replace('full-driver-stdin-syntax-result.json','full-driver-stdin-compile-result.json')
(ROOT/'readonly_compile_check.py').write_text(s,encoding='utf-8',newline='\n')

s=(PREV/'apply_reuse_candidate.py').read_text(encoding='utf-8')
s=s.replace('988c7b4b6c3493a7501173a0eeafd3d8e65631683fde230a59a1ffc6a2629545','OLD_SOURCE_PLACEHOLDER')
s=s.replace('d862b3ae6cf8da953bee7a8b6a80d563bae4a167778e87595935a35355be54f2',manifest['prototype_sha256'])
s=s.replace('OLD_SOURCE_PLACEHOLDER',manifest['baseline_source_sha256'])
s=s.replace('df596e2e65eb59deb185b4decde331453f6d95a14dc150eae2631cda6ccb514e',manifest['baseline_library_sha256'])
s=s.replace('vendor_rf_rx_mbuf_reuse.h','vendor_rf_tx_zero_cache.h')
s=s.replace('gnb-mbuf-reuse-','gnb-tx-zero-cache-').replace('.mbuf-reuse-new','.tx-zero-cache-new')
s=s.replace('DPDKRF_GNB_REUSE_RX_MBUF=1','DPDKRF_GNB_TX_ZERO_CACHE=1')
s=s.replace('Owned gNB RF-off candidate','Owned gNB RF-off TX-zero-cache candidate')
# Bind the added header too, not merely the generated C source.
needle=" assert sha(ASSETS/'prototype-dpdkrf_lib.c')==NEW_SOURCE"
assert s.count(needle)==1
s=s.replace(needle,needle+"\n assert sha(ASSETS/'vendor_rf_tx_zero_cache.h')=='"+manifest['header_sha256']+"'",1)
(ROOT/'apply_zero_cache_candidate.py').write_text(s,encoding='utf-8',newline='\n')

sources=json.loads((PREV/'current_source/manifest.json').read_text())
sources['files']['dpdkrf_lib.c']['sha256']=manifest['baseline_source_sha256']
sources['files']['dpdkrf_lib.c']['bytes']=(PREV/'prototype-dpdkrf_lib.c').stat().st_size
h=PREV/'vendor_rf_rx_mbuf_reuse.h'
sources['files']['vendor_rf_rx_mbuf_reuse.h']={'sha256':hashlib.sha256(h.read_bytes()).hexdigest(),'bytes':h.stat().st_size,'mode':436,'uid':1001,'gid':1001}
(ROOT/'current_source').mkdir(exist_ok=True)
(ROOT/'current_source/manifest.json').write_text(json.dumps(sources,indent=2)+'\n',encoding='utf-8',newline='\n')

s=(PREV/'test_deployment_guards.py').read_text(encoding='utf-8')
s=s.replace('apply_reuse_candidate.py','apply_zero_cache_candidate.py').replace('vendor_rf_rx_mbuf_reuse.h','vendor_rf_tx_zero_cache.h').replace('gnb-mbuf-reuse-','gnb-tx-zero-cache-')
(ROOT/'test_deployment_guards.py').write_text(s,encoding='utf-8',newline='\n')
print('Prepared local compile, stage/apply/rollback and guard-test candidates')
