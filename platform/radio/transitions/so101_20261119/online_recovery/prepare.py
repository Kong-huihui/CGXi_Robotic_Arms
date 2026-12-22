"""Build a reversible single-object update on top of the cold-start receiver."""
import hashlib
import json
from pathlib import Path

out=Path(__file__).resolve().parent
prior=out.parent/'online_search'
prev=json.loads((prior/'compilation-summary.json').read_bytes())
operation=prev['operation'].rsplit('/',1)[0]+'/so101-targeted-ssb-20261120'

def write(name, data):
    (out/name).write_text(data,encoding='utf-8',newline='\n')

def once(text, old, new):
    assert text.count(old)==1,old
    return text.replace(old,new)

def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

source=(prior/'nr_initial_sync.c').read_text()
updated=once(source,'ssbInfo->targetNidCell < 0 && ssbInfo->nFrames == 2','ssbInfo->nFrames == 2')
updated=once(updated,'        if (nr_pbch_decode(NULL,','        if (!bs_target_matches(ssbInfo->targetNidCell, candidate->pci))\n          continue;\n        if (nr_pbch_decode(NULL,')
updated=once(updated,'sss=%.4f dmrs=%.4f\\n','sss=%.4f dmrs=%.4f target=%d\\n')
updated=once(updated,'candidate->sss, candidate->dmrs);','candidate->sss, candidate->dmrs, ssbInfo->targetNidCell);')
header=(prior/'oai_sync_private_iq.h').read_text()
new_header=header+'\nstatic inline int bs_target_matches(int target, int pci)\n{\n  return pci >= 0 && pci < 1008 && (target < 0 || target == pci);\n}\n'
write('nr_initial_sync.c',updated);write('oai_sync_private_iq.h',new_header)
write('source-plan.json',json.dumps(dict(operation=operation,source_before_sha256=digest(source),
    source_candidate_sha256=digest(updated),header_before_sha256=digest(header),header_candidate_sha256=digest(new_header),
    change='Use the verified native SSB candidates in same-cell resynchronization and require the requested physical cell identity before native PBCH decode and CRC.'),indent=2)+'\n')
build=(prior/'build_isolated.py').read_text()
build=once(build,prev['active_main'],prev['candidate_main_sha256'])
build=once(build,'private/sync-headroom-20261119/stage/libPHY_NR_UE.a','private/'+prev['operation'].split('/')[-1]+'/stage/libPHY_NR_UE.a')
build=once(build,'1a67443823547389cdef034408e96afa9a9a4ccc681f65cb53278d0583e82413',prev['candidate_archive_sha256'])
write('build_isolated.py',build)
test=(prior/'test_scale.c').read_text()
test=once(test,' bs_candidate candidates',' assert(bs_target_matches(-1, 1007) && bs_target_matches(0, 0) && bs_target_matches(83, 83));\n assert(!bs_target_matches(83, 0) && !bs_target_matches(0, -1) && !bs_target_matches(-1, 1008));\n bs_candidate candidates')
write('test_scale.c',test)
for name in ['install.py','prepare_install.py','run_install.py','run_build.py']:
    write(name,(prior/name).read_text().replace(prev['operation'].split('/')[-1],operation.split('/')[-1]))
