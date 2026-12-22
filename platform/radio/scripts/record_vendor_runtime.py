from remote_ops import run
from pathlib import Path
import json
root='/home/oi/lfq/oi-wireless-ran'
commands={
 'head':f'git -C {root} rev-parse HEAD',
 'amp_diff':f'git -C {root} diff -- openair1/PHY/impl_defs_top.h',
 'timestamps':f'stat -c "%y %n" {root}/openair1/PHY/impl_defs_top.h {root}/cmake_targets/ran_build/build/nr-uesoftmodem',
 'binary_sha256':f'sha256sum {root}/cmake_targets/ran_build/build/nr-uesoftmodem',
 'sss_call_disassembly':f'objdump -d --disassemble=init_context_synchro_nr {root}/cmake_targets/ran_build/build/nr-uesoftmodem',
}
record={'role':'vendor_ue','source_directory':root,'conclusion':'Actual supplier UE binary initializes SSS with 2048 (AMP_SHIFT 11); clean HEAD has AMP_SHIFT 9.'}
for k,command in commands.items():
 result=run('vendor_ue',command,30)
 assert result.get('exit')==0,result
 record[k]=result['stdout'].strip()
Path('evidence/vendor-ue-runtime-amp.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(record['conclusion'])
