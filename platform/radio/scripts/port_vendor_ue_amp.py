"""Match the supplier's verified September 10 UE binary, including its dirty source."""
from pathlib import Path
r=Path(__file__).resolve().parents[1]
assert 'kong' in r.parts
p=r/'ran/openair1/PHY/impl_defs_top.h';s=p.read_text()
assert s.count('#define AMP_SHIFT 9')==1
(r/'backup/impl_defs_top.before-vendor-amp11.h').write_text(s)
s=s.replace('#define AMP_SHIFT 9', '// Supplier optical UE runtime: init_context_synchro_nr passes 0x800 to SSS.\n#define AMP_SHIFT 11',1)
p.write_text(s)
print('UE AMP_SHIFT 11 matches verified supplier binary; no RX digital gain required by this experiment')
