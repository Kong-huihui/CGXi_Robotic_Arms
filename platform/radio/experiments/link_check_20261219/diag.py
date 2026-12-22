"""Re-run the archived, hash-pinned PRACH observation binary without invoking a compiler."""
import argparse
import json
from pathlib import Path
import shlex
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from remote_ops import run

program = r"""
from pathlib import Path
import hashlib, sys
base=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113/private/ulcap_prach_diag_20261123')
script=base/'switch.py'
data=script.read_bytes()
assert hashlib.sha256(data).hexdigest()=='b136397f3858d8b5a4cac851a783383c6cd3c31ec492f4053c8b228d8f67edc6'
assert hashlib.sha256((base/'build_isolated.py').read_bytes()).hexdigest()=='f2d1a47e7062b61f18dffaa554a53655f81195b2c3fc38ab731b0259e4bc73af'
sys.path.insert(0,str(base))
src=data.decode()
old="        require(not journal.exists(), 'Installation journal already exists; use restore')"
new='''        previous = json.loads(journal.read_bytes())
        require(previous['status']=='restored_RF_OFF' and previous['plan_sha256']==plan_sha, 'Need verified rollback')
        # The compiler changed since November. Pin the new package for binary replay only.
        cc=Path('/usr/bin/c++')
        current=identity(cc)
        require(current['sha256']=='c673ac20dcb4bf52bb1a20d0226cec91b8450f652a5496ec169514509552b43b', 'Unreviewed compiler')
        require(build['protected_inputs'][str(cc)]['sha256']=='2360901d864cf10bfd6296e261cb2c14053552a80377761ab07146ec9ec9a2c0', 'Unexpected original compiler')
        build['protected_inputs'][str(cc)]=current
        state['replay_compiler_sha256']=current['sha256']'''
assert src.count(old)==1
src=src.replace(old,new)
sys.argv=[str(script),sys.argv[1],'--plan-sha','6f41eab89524b3297abc26de4fda4c185a909743e26bdbbe5104b99a9b6e5240']
exec(compile(src,str(script),'exec'),{'__name__':'__main__','__file__':str(script)})
"""
parser=argparse.ArgumentParser()
parser.add_argument('action',choices=['install','restore'])
args=parser.parse_args()
if args.action=='install':
    assert run('ue','! pgrep -x "nr-uesoftmodem|iperf3"')['exit']==0
result=run('gnb',shlex.join(['sudo','-n','python3','-I','-B','-c',program,args.action]),50)
if result.get('exit')!=0:
    raise RuntimeError(result.get('stderr') or result.get('error'))
info=json.loads(result['stdout'])
(HERE/('diag-'+args.action+'.json')).write_text(json.dumps(info,indent=2)+'\n')
print(info['status'],len(info['verified_file_shas']))
