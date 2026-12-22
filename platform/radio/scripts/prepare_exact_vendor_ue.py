from remote_ops import run
import shlex
root='/home/yuzhuo/fix_oran/hardware_migration_20261113'
code=f'''from pathlib import Path
r=Path({root!r})
p=r/'reference-ue/openair1/PHY/impl_defs_top.h'
s=p.read_text()
assert s.count('#define AMP_SHIFT 9')==1
p.write_text(s.replace('#define AMP_SHIFT 9','#define AMP_SHIFT 11',1))
print('Reference UE now matches binary-verified supplier working tree AMP_SHIFT11')
'''
result=run('gnb','python3 -c '+shlex.quote(code),20)
assert result.get('exit')==0,result
print(result['stdout'].strip())
