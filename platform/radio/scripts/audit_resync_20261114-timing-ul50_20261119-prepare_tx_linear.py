"""Prepare a bounded UE digital-amplitude comparison from the measured observer."""
from pathlib import Path
import json
A=Path(__file__).resolve().parent
out=A/'tx_linear';out.mkdir(exist_ok=True)
s=(A/'build_tx_observer.py').read_text()
s=s.replace("'2f9d29a3d5e498d73f67b0aa7151c2ea56030b50e713d044a0b7b69e6a3ea817'","'9f89bda3336c02210b2a0b8c89c6ee3ff904f319d49bf9f333df39377ecd99d1'")
s=s.replace("'e665a0096baff8a1d4160769796fd9e74978343903cb7735d47a1b68bafa17db'","'b239afbc8192c616b6a3979ba7a01e32954be051e569be0a8655474f16f7cd2f'")
s=s.replace("B/'CMakeCache.txt')","B/'CMakeCache.txt',src.parent/'ue_tx_observer.h')")
lo=s.index("stage=A/'stage'");hi=s.index("candidate=stage/",lo)
s=s[:lo]+'''stage=A/'stage02';stage.mkdir(exist_ok=False);before=src.read_text();after=before
anchor='int32_t value = (int32_t)source[j] * 16;'
assert after.count(anchor)==1
after=after.replace(anchor,'int32_t value = (int32_t)source[j] * own_tx_factor;',1)
anchor='    const char *observer=getenv("DPDKRF_UE_TX_OBSERVER");'
assert after.count(anchor)==1
after=after.replace(anchor,''' + repr('''    const char *factor=getenv("DPDKRF_UE_TX_LINEAR_FACTOR");
    AssertFatal(factor && (!strcmp(factor,"4") || !strcmp(factor,"8") || !strcmp(factor,"16")),"Explicit TX factor4/8/16 required\\n");
    own_tx_factor=atoi(factor);
''')+'''+anchor,1)
anchor='fprintf(stderr,"OWN_UE_TX_OBSERVER_INIT waveform_unchanged=1 sample_rate=122880000 bin_seconds=5\\\\n");'
assert after.count(anchor)==1
after=after.replace(anchor,'fprintf(stderr,"OWN_UE_TX_OBSERVER_INIT observer_only=1 scale_factor=%d sample_rate=122880000 bin_seconds=5\\\\n",own_tx_factor);',1)
'''+s[hi:]
s=s.replace("baseline=link.copy();baseline[baseline.index('-o')+1]","baseline=link.copy();baseline[baseline.index(original_obj)]=str(R/'private/ue-tx-observer-20261119/stage/dpdkrf_oai.c.o');baseline[baseline.index('-o')+1]")
(out/'build_tx_linear.py').write_text(s)
h=(A/'ue_tx_observer.h').read_text().replace('#define OWN_TX_BINS 2048','#define OWN_TX_BINS 2048\nstatic int own_tx_factor=16;')
h=h.replace('clipped=%lu waveform_unchanged=1\\n",calls,components,clipped','clipped=%lu observer_only=1 scale_factor=%d\\n",calls,components,clipped,own_tx_factor')
(out/'ue_tx_observer.h').write_text(h)
s=(A/'switch_tx_observer.py').read_text().replace('ue-tx-observer-20261119','ue-tx-linear-20261119')
s=s.replace("if dst.name!='ue_tx_observer.h':assert sha(dst)==build['protected'][str(dst)]\n                else:assert not dst.exists(),'Unowned header already exists'","assert sha(dst)==build['protected'][str(dst)]")
s=s.replace("S=A/'stage'","S=A/'stage02'")
(out/'switch_tx_linear.py').write_text(s)
print(json.dumps({'prepared':str(out),'factors':[4,8,16],'old_factor':16,'RF_control_changes':False}))
