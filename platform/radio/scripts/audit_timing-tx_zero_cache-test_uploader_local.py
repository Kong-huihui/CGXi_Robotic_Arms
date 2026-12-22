"""In-memory SSH mock: uploader defaults to inspect; no host is contacted."""
from pathlib import Path
import contextlib,importlib.util,io,json,shutil,tempfile
BASE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('upload',BASE/'deploy_authorized.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class RemoteFile(io.BytesIO):
    def __init__(self,store,path,mode):self.store=store;self.path=path;self.mode=mode;super().__init__(store.get(path,b''))
    def close(self):
        if 'w' in self.mode:self.store[self.path]=self.getvalue()
        super().close()
class Sftp:
    def __init__(self):self.store={}
    def stat(self,path):return object()
    def mkdir(self,path):pass
    def open(self,path,mode):return RemoteFile(self.store,path,mode)
    def chmod(self,path,mode):assert mode==0o644
    def close(self):pass
class Client:
    def __init__(self):self.sftp=Sftp();self.closed=False
    def open_sftp(self):return self.sftp
    def close(self):self.closed=True

checks=[]
with tempfile.TemporaryDirectory(prefix='zero-uploader-test-') as temp:
    tmp=Path(temp)
    for rel in ['manifest.json',*m.FILES]:
        dst=tmp/rel;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(BASE/rel,dst)
    m.BASE=tmp;manifest=json.loads((tmp/'manifest.json').read_text())
    clients=[];calls=[]
    def connect(role):
        assert role=='gnb';c=Client();clients.append(c);return c
    m.remote_ops.connect=connect
    state={'status':'applied_default_off','RF_started':False,'operation':m.ROOT+'/backups/gnb-tx-zero-cache-test',
           'before':{m.ROOT+'/driver-source/dpdkrf_lib.c':{'sha256':manifest['baseline_source_sha256']},
                     m.ROOT+'/driver-source/OAI_IF/libdpdkrf.so':{'sha256':manifest['baseline_library_sha256']}},
           'after_source':manifest['prototype_sha256'],'new_header_sha256':manifest['header_sha256'],
           'candidate_lib_sha256':'fixture-ELF','protected_before':{'x':'same'},'protected_after_build':{'x':'same'}}
    def helper(c,h,args):
        calls.append(args)
        return {'exit':0,'stderr':'','result':state if args else {'status':'inspected_read_only'}}
    m.run_helper=helper
    def retrieve(c,path,target):target.write_text(json.dumps(state) if path.endswith('manifest.json') else 'fixture build output',encoding='utf-8')
    m.retrieve=retrieve
    with contextlib.redirect_stdout(io.StringIO()):record=m.deploy()
    assert calls==[''] and 'execute' not in record and clients[-1].closed
    assert record['upload_exact_bytes_verified'] and len(clients[-1].sftp.store)==4
    checks.append({'case':'default_inspect_never_execute','pass':True})
    calls.clear()
    with contextlib.redirect_stdout(io.StringIO()):record=m.deploy(True)
    assert calls==['',' --execute'] and record['authoritative_manifest_retrieved'] and clients[-1].closed
    checks.append({'case':'explicit_execute_after_inspect_and_retrieve','pass':True})
    count=len(clients);header=tmp/'vendor_rf_tx_zero_cache.h';header.write_bytes(header.read_bytes()+b'\n')
    try:m.deploy();raise RuntimeError('Expected asset hash rejection')
    except AssertionError:pass
    assert len(clients)==count
    checks.append({'case':'unreviewed_bytes_rejected_before_network','pass':True})
(BASE/'uploader-local-test-results.json').write_text(json.dumps({'scope':'Pure local tempfile and in-memory SSH mocks, no remote operations','cases':checks},indent=2)+'\n')
print(json.dumps(checks))
