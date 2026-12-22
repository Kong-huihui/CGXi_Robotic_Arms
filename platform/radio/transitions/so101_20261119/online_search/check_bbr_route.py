"""Exercise route acquisition and cleanup inside an isolated UE Linux network namespace."""
from pathlib import Path
import json,shlex,sys
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parents[1]))
from remote_ops import run
helper=(here.parent/'overrides/scripts/image_tcp_route.py').read_text()
checks="""
dev='oaitun_ue1';peer='10.45.0.1'
def change(*a):ip(*a,change=True)
change('link','add',dev,'type','dummy')
change('link','set',dev,'up')
change('addr','add','10.45.0.44/24','dev',dev)
change('rule','add','from','10.45.0.44','lookup','9999')
change('route','add','table','9999','default','dev',dev)
report={}
with image_sender_route(dev,peer,report):
    assert report['applied'] and not report['restored']
assert report['restored']
try:
    with image_sender_route(dev,peer,report):raise InterruptedError()
except InterruptedError:pass
assert report['restored']
change('route','add','table','9999',peer+'/32','dev',dev)
original=ip('-j','route','show','table','9999','exact',peer+'/32')
try:
    with image_sender_route(dev,peer,{}):raise AssertionError('Conflicting route accepted')
except RuntimeError as exc:assert 'already' in str(exc)
assert ip('-j','route','show','table','9999','exact',peer+'/32')==original
print(json.dumps(dict(isolated_namespace=True,normal_cleanup=True,interrupted_cleanup=True,foreign_route_preserved=True)))
"""
reply=run('ue','sudo -n unshare -n /usr/bin/python3 -c '+shlex.quote(helper+'\n'+checks),15)
if reply.get('exit')!=0:raise RuntimeError(reply)
receipt=json.loads(reply['stdout'])
(here/'bbr-route-test.json').write_text(json.dumps(receipt,indent=2)+'\n',newline='\n')
print(receipt)
