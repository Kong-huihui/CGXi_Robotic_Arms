"""Local file transaction fault tests. No SSH; emulate Linux metadata/symlink on Windows."""
from contextlib import redirect_stdout, ExitStack
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
import install_prach_nic_capture as module

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

class Fixture:
    def __init__(self, role='ue', registry_before=False):
        self.temp=tempfile.TemporaryDirectory(prefix='prach-nic-installer-test-')
        self.root=Path(self.temp.name).resolve()/role;self.role=role
        self.stage=self.root/'control/install';self.stage.mkdir(parents=True)
        self.adapter=self.root/'ran/build-dpdkrf/liboai_dpdkrfdevif.so'
        self.lower=self.root/('driver-source/OAI_IF/libdpdkrf.so' if role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so')
        self.exe=self.root/('ran/build-dpdkrf/nr-softmodem' if role=='gnb' else 'ran/build-dpdkrf/nr-uesoftmodem')
        self.source=self.root/'ran/source.c';self.registry=self.root/'configs/prach-capture-registry.json'
        self.alias=self.adapter.parent/'liboai_device.so'
        for p in [self.adapter,self.lower,self.exe,self.source]:p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(('original-'+p.name).encode())
        self.registry.parent.mkdir(parents=True)
        if registry_before:self.registry.write_bytes(b'{"old_registry":true}\n')
        artifacts={}
        for name,target in ({'adapter':self.adapter} if role=='gnb' else {'adapter':self.adapter,'lower':self.lower}).items():
            candidate=self.root/'private/candidate'/target.name;candidate.parent.mkdir(parents=True,exist_ok=True);candidate.write_bytes(('candidate-'+name).encode())
            artifacts[name]=dict(target=str(target),candidate=str(candidate),original_sha256=sha(target),candidate_sha256=sha(candidate))
        protected={str(p):sha(p) for p in [self.exe,self.source]+([self.lower] if role=='gnb' else [])}
        self.plan=dict(role=role,root=str(self.root),artifacts=artifacts,protected=protected,nic_capture=role=='ue',build_receipt_sha256='a'*64)
        (self.stage/'plan.json').write_text(json.dumps(self.plan))
        self.before={str(p):p.read_bytes() for p in [self.adapter,self.lower,self.exe,self.source]}
        self.old_registry=self.registry.read_bytes() if self.registry.exists() else None

    def execute(self, rollback=False, replace_fault=None, copy_fault=False):
        original_resolve=Path.resolve;original_symlink=Path.is_symlink
        original_replace=os.replace;original_copy=shutil.copyfileobj
        fired=False
        def resolve(p,*a,**kw):return self.adapter if p==self.alias else original_resolve(p,*a,**kw)
        def symlink(p):return True if p==self.alias else original_symlink(p)
        def replace(src,dst):
            nonlocal fired
            if not fired and replace_fault and Path(dst)==replace_fault:
                fired=True;raise OSError('INJECT_REPLACE_FAILURE')
            return original_replace(src,dst)
        def copy(src,dst,*a,**kw):
            nonlocal fired
            if copy_fault and not fired:
                fired=True;dst.write(b'partial');raise OSError('INJECT_PARTIAL_COPY')
            return original_copy(src,dst,*a,**kw)
        env={'ROOT':str(self.root),'STAGE':str(self.stage),'ROLE':self.role,'ROLLBACK':rollback}
        with ExitStack() as stack:
            stack.enter_context(patch.object(Path,'resolve',resolve));stack.enter_context(patch.object(Path,'is_symlink',symlink))
            stack.enter_context(patch.object(os,'chown',lambda *a:None,create=True))
            stack.enter_context(patch.object(os,'replace',replace));stack.enter_context(patch.object(shutil,'copyfileobj',copy))
            output=stack.enter_context(redirect_stdout(io.StringIO()))
            try:exec(compile(module.REMOTE,'<installer-remote>','exec'),env)
            except SystemExit as error:assert rollback and error.code is None
        return json.loads(output.getvalue())

    def pristine(self):
        assert all(Path(p).read_bytes()==v for p,v in self.before.items())
        assert (self.registry.read_bytes() if self.registry.exists() else None)==self.old_registry
        assert not list(self.stage.glob('replace-*'))

    def close(self):self.temp.cleanup()

passed=[]
for role in ['gnb','ue']:
    for registry in [False,True]:
        f=Fixture(role,registry)
        try:
            result=f.execute();assert result['status']=='installed_rf_off'
            r=json.loads(f.registry.read_text());assert r['nic_capture']==(role=='ue') and len(r['files'])==3
            f.execute(True);f.pristine();passed.append(role+'-roundtrip-registry-'+str(registry))
        finally:f.close()
for fault in ['lower','registry','copy']:
    for registry in [False,True]:
        f=Fixture('ue',registry)
        try:
            try:f.execute(replace_fault=f.lower if fault=='lower' else f.registry if fault=='registry' else None,copy_fault=fault=='copy')
            except OSError:pass
            else:raise AssertionError('fault not raised')
            f.pristine();passed.append('auto-rollback-'+fault+'-registry-'+str(registry))
        finally:f.close()
for mutation in ['adapter','lower','source','registry','backup']:
    f=Fixture('ue',True)
    try:
        f.execute()
        path={'adapter':f.adapter,'lower':f.lower,'source':f.source,'registry':f.registry,'backup':f.stage/'lower.before.so'}[mutation]
        path.write_bytes(b'FOREIGN_CHANGE')
        current={p:p.read_bytes() for p in [f.adapter,f.lower,f.source,f.registry]}
        try:f.execute(True)
        except AssertionError:pass
        else:raise AssertionError('foreign mutation not rejected')
        assert all(p.read_bytes()==data for p,data in current.items());passed.append('reject-'+mutation)
    finally:f.close()
for role in ['gnb','ue']:
    plan=module.make_plan(role)
    assert len(plan['artifacts'])==(1 if role=='gnb' else 2)
    assert not any(v['target'] in plan['protected'] for v in plan['artifacts'].values())
    passed.append('real-receipt-plan-'+role)
receipt={'scope':'Local synthetic-files transaction tests; no SSH/RF. Windows chown and alias symlink are emulated.',
         'groups':len(passed),'passed':passed,'installer_sha256':sha(ROOT/'install_prach_nic_capture.py')}
Path(__file__).with_name('nic-installer-test-result.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
print(json.dumps(receipt,indent=2))
