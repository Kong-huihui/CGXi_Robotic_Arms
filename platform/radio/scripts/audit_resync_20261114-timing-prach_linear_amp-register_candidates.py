"""RF-off exact registry transaction; default inspect, --execute writes only registries.

--rollback --execute is intended AFTER exact main/source/header rollback to 3e.
No radio signals, build, source edits or binary installs are performed here.
"""
from pathlib import Path
import argparse,copy,hashlib,json,os,shutil,time

ROOT=Path('/home/kong/fix_oran/hardware_migration_20261113')
OP=ROOT/'private/ue-prach-linear-amp-20261114T103421'
SYNC=ROOT/'configs/ue-sync-iq-gain2-registry.json'
PRACH=ROOT/'configs/ue-prach-linear-amp-registry.json'
RECEIPT=OP/'registry-update-manifest.json'
BACKUP=OP/'before-registry-update'
MAIN=ROOT/'ran/build-dpdkrf/nr-uesoftmodem'
PRACH_SOURCE=ROOT/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c'
PRACH_HEADER=ROOT/'ran/common/utils/oai_prach_linear_amp.h'
OLD_MAIN='3e7be767665a241c3ad25e91808d091774ccbb4baf9b4a8e742ae02487597031'
NEW_MAIN='465b03211cd612307e9a77dcd2ba30d5cadf1b5c662ba47b2d21ca8b79b7d32a'
OLD_SOURCE='a14c07aafdf05ae29f42358e8395fcd2f27059dc2878ca52c452e94f5d3cc0aa'
OLD_SYNC_SHA='e897129b43ca1991e1d7383e83ef144b45d71a50ceeb75c5b51a423e9dc45a7b'
BUILD_MANIFEST_SHA='4f246cc27a1a366a8fdf3db11a37b2a6add89cf8e5fbdd939365e739cea945c9'
FILES={
    str(MAIN):NEW_MAIN,
    str(ROOT/'ran/executables/nr-ue.c'):'90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461',
    str(ROOT/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c'):'40d8a6e3e2b4aa5f0893c19bfd351893d9b051f6a340b1436d020898c0c01391',
    str(ROOT/'ran/openair1/PHY/NR_UE_TRANSPORT/oai_sync_private_iq.h'):'5d6e637fc1921b603f2b379a367637eaebe6cc5aabbf2e7a1bc876161908a6f6',
    str(PRACH_SOURCE):'4d5c1f4a13292ca14bd458931bc3d42c735439554275da383e12df6ba1ee6941',
    str(PRACH_HEADER):'7a308018f4945ba6908b06b00a4ffcfe7c4279f5a0dd90bd80a15a3031199a18',
}

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def encoded(value):return (json.dumps(value,indent=2)+'\n').encode()
def digest(data):return hashlib.sha256(data).hexdigest()
def plain(path):
    assert path.resolve()==path and not path.is_symlink(),('Unsafe path',str(path))
def idle():
    for p in Path('/proc').glob('[0-9]*'):
        try:
            assert (p/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem','lte-softmodem','lte-uesoftmodem'),('Radio active',p.name)
            args=(p/'cmdline').read_bytes().split(b'\0')
            assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in args if x),('Supervisor active',p.name)
        except (FileNotFoundError,ProcessLookupError):pass
def metadata(path):
    s=path.stat();return {'sha256':sha(path),'mode':s.st_mode&0o777,'uid':s.st_uid,'gid':s.st_gid,'atime_ns':s.st_atime_ns,'mtime_ns':s.st_mtime_ns}
def files(mode):
    for name,expected in FILES.items():
        p=Path(name)
        if mode=='old' and p==PRACH_HEADER:
            assert not p.exists() and not p.is_symlink();continue
        if mode=='old' and p==MAIN:expected=OLD_MAIN
        if mode=='old' and p==PRACH_SOURCE:expected=OLD_SOURCE
        plain(p);assert p.is_file() and sha(p)==expected,('Candidate file changed',name)
def payloads(old_bytes):
    assert digest(old_bytes)==OLD_SYNC_SHA
    sync=json.loads(old_bytes);assert sync['schema']==1 and sync['mode']=='sync-private-copy-x2-business-rx1'
    assert sync['files'][str(MAIN)]==OLD_MAIN
    new_sync=copy.deepcopy(sync);new_sync['files'][str(MAIN)]=NEW_MAIN
    expected=copy.deepcopy(new_sync);expected['files'][str(MAIN)]=OLD_MAIN;assert expected==sync
    prach={'schema':1,'mode':'prach-digital-reference-v1','files':FILES,
           'operation':str(OP),'build_manifest_sha256':BUILD_MANIFEST_SHA,
           'default_without_flag':'OFF','allowed_coefficients':[32,64,128],
           'scope':'Explicit fixed PRACH digital coefficient only; requested dBm unchanged; not calibrated RF power or power-ramping proof.'}
    return {SYNC:encoded(new_sync),PRACH:encoded(prach)}
def verify_build():
    plain(OP);assert OP.parent==ROOT/'private'
    assert sha(OP/'manifest.json')==BUILD_MANIFEST_SHA
    built=json.loads((OP/'manifest.json').read_bytes())
    assert built['candidate_main_sha256']==NEW_MAIN and built['baseline_link_sha256']==OLD_MAIN
    installed=json.loads((OP/'install-manifest.json').read_bytes())
    assert installed['status']=='installed_default_off_RF_off' and installed['protected_unchanged']
def inspect():
    idle();verify_build();files('new');plain(SYNC);plain(PRACH)
    assert sha(SYNC)==OLD_SYNC_SHA and not PRACH.exists() and not PRACH.is_symlink()
    assert not RECEIPT.exists() and not BACKUP.exists(),'Already attempted registry transaction'
    data=payloads(SYNC.read_bytes())
    return {'status':'RF_off_registry_plan_verified','operation':str(OP),'before':{str(SYNC):OLD_SYNC_SHA,str(PRACH):None},
            'after':{str(p):digest(raw) for p,raw in data.items()},'RF_started':False,'binary_changes':False}
def atomic(path,data,meta,restore_time=False):
    temp=path.with_name(path.name+'.prach-registry-new');assert not temp.exists() and not temp.is_symlink()
    identity=None
    try:
        with temp.open('xb') as out:
            identity=(os.fstat(out.fileno()).st_dev,os.fstat(out.fileno()).st_ino);out.write(data)
        os.chown(temp,meta['uid'],meta['gid']);os.chmod(temp,meta['mode'])
        os.replace(temp,path)
        if restore_time:os.utime(path,ns=(meta['atime_ns'],meta['mtime_ns']))
    finally:
        if temp.exists() and identity:
            s=temp.stat();assert (s.st_dev,s.st_ino)==identity;temp.unlink()
def save(state):
    temp=RECEIPT.with_suffix('.tmp');assert not temp.exists()
    temp.write_bytes(encoded(state));os.replace(temp,RECEIPT)
def restore(state=None,internal=False):
    idle();plain(OP)
    if state is None:state=json.loads(RECEIPT.read_bytes())
    assert state['operation']==str(OP) and state['build_manifest_sha256']==BUILD_MANIFEST_SHA
    files('new' if internal else 'old')
    old=BACKUP/SYNC.name;plain(old);assert sha(old)==OLD_SYNC_SHA
    assert json.loads((BACKUP/(PRACH.name+'.absent.json')).read_bytes())=={'path':str(PRACH),'existed':False}
    data=payloads(old.read_bytes())
    assert state['after']=={str(p):digest(raw) for p,raw in data.items()}
    plain(SYNC);plain(PRACH)
    assert sha(SYNC) in (OLD_SYNC_SHA,digest(data[SYNC])),'Foreign sync registry'
    if PRACH.exists():assert sha(PRACH)==digest(data[PRACH]),'Foreign PRACH registry'
    atomic(SYNC,old.read_bytes(),state['sync_metadata'],True)
    if PRACH.exists():PRACH.unlink()
    actual=metadata(SYNC);expected=state['sync_metadata']
    assert all(actual[k]==expected[k] for k in ('sha256','mode','uid','gid','mtime_ns'))
    assert not PRACH.exists();idle()
    state.update(status='registries_rolled_back_exact',rollback_unix=time.time(),main_already_restored=not internal)
    save(state);return state
def apply():
    state=inspect();old=SYNC.read_bytes();data=payloads(old)
    state.update(status='prepared',build_manifest_sha256=BUILD_MANIFEST_SHA,sync_metadata=metadata(SYNC))
    BACKUP.mkdir(mode=0o700,exist_ok=False);shutil.copy2(SYNC,BACKUP/SYNC.name)
    (BACKUP/(PRACH.name+'.absent.json')).write_bytes(encoded({'path':str(PRACH),'existed':False}))
    assert sha(BACKUP/SYNC.name)==OLD_SYNC_SHA;save(state)
    try:
        idle();files('new');assert SYNC.read_bytes()==old and not PRACH.exists()
        for path,raw in data.items():atomic(path,raw,state['sync_metadata'])
        assert {str(p):sha(p) for p in data}==state['after'];files('new');idle()
        state.update(status='registered_RF_off',registered_unix=time.time());save(state);return state
    except BaseException as exc:
        state.update(status='failed',error=repr(exc));save(state)
        try:restore(state,internal=True)
        except BaseException as rollback_error:state['rollback_error']=repr(rollback_error);save(state)
        raise
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');p.add_argument('--rollback',action='store_true');a=p.parse_args()
    if a.rollback:assert a.execute;result=restore()
    else:result=apply() if a.execute else inspect()
    print(json.dumps(result,indent=2))
