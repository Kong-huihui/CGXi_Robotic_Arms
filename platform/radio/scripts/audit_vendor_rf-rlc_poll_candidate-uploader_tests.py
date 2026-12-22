"""Local mocked transport tests; no SSH or remote writes."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).parent))
import upload_gnb_rlc_poll as u

class SFTP:
    def mkdir(self,*a,**k):pass
    def close(self):pass
    def open(self,name,mode):return io.BytesIO(u.FILES[Path(name).name].read_bytes())
class Client:
    def open_sftp(self):return SFTP()
    def close(self):pass

checks=[]
for scenario in ['timeout_rollback_ok','apply_failed_rollback_failed','active_rf','success']:
    calls=[]
    def fake_run(client,argv,timeout=90):
        action=argv[4];calls.append(action)
        if action=='plan':return {'returncode':0,'stdout':json.dumps({'commands':[{'command_sha256':s} for s in u.COMMAND_SHAS],'running_radios':[{'pid':42}] if scenario=='active_rf' else []}),'stderr':''}
        if action=='apply':
            if scenario=='timeout_rollback_ok':raise TimeoutError('synthetic transport timeout')
            if scenario=='apply_failed_rollback_failed':return {'returncode':1,'stdout':'','stderr':'synthetic compiler error'}
            return {'returncode':0,'stdout':json.dumps({'phase':'complete','source_sha256':u.AFTER_SOURCE,'main_sha256':'a'*64}),'stderr':''}
        if action=='rollback':return {'returncode':1 if scenario=='apply_failed_rollback_failed' else 0,'stdout':'synthetic rollback receipt','stderr':''}
        raise AssertionError(action)
    u.connect=lambda role:Client();u.run=fake_run
    with tempfile.TemporaryDirectory() as td:
        u.B=Path(td);sys.argv=['uploader','--execute']
        error=None
        with contextlib.redirect_stdout(io.StringIO()):
            try:u.main()
            except (RuntimeError,TimeoutError) as exc:error=exc
        report=json.loads(next(Path(td).glob('upload-execution-*.json')).read_text())
        if scenario=='success':assert error is None and calls==['plan','apply']
        elif scenario=='active_rf':assert error is not None and calls==['plan']
        else:
            assert error is not None and calls==['plan','apply','rollback']
            assert report['rf_restart_forbidden']==(scenario=='apply_failed_rollback_failed')
        checks.append(scenario)
print(json.dumps({'mocked_uploader_tests':checks,'passed':True,'network_used':False}))
