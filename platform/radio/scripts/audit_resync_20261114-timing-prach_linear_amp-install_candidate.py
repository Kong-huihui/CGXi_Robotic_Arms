"""Exact install/rollback of reviewed PRACH linear-amplitude candidate; default inspect.

Requires a separately authorized RF-off window. This script never starts or
signals a radio, never runs a build, and never changes the production archive,
object cache, adapter, lower driver, DFT or LDPC. The absent option remains OFF.
"""
from pathlib import Path
import argparse,hashlib,json,os,shutil,time

R=Path('/home/kong/fix_oran/hardware_migration_20261113')
B=R/'ran/build-dpdkrf'
OP=R/'private/ue-prach-linear-amp-20261114T103421'
BUILD_MANIFEST_SHA='4f246cc27a1a366a8fdf3db11a37b2a6add89cf8e5fbdd939365e739cea945c9'
SOURCE=R/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c'
HEADER=R/'ran/common/utils/oai_prach_linear_amp.h'
EXE=B/'nr-uesoftmodem'
BEFORE_SOURCE='a14c07aafdf05ae29f42358e8395fcd2f27059dc2878ca52c452e94f5d3cc0aa'
BEFORE_MAIN='3e7be767665a241c3ad25e91808d091774ccbb4baf9b4a8e742ae02487597031'
NEW_SOURCE='4d5c1f4a13292ca14bd458931bc3d42c735439554275da383e12df6ba1ee6941'
NEW_HEADER='7a308018f4945ba6908b06b00a4ffcfe7c4279f5a0dd90bd80a15a3031199a18'
NEW_MAIN='465b03211cd612307e9a77dcd2ba30d5cadf1b5c662ba47b2d21ca8b79b7d32a'
LOWER=R/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'
LOWER_SHA='60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'

def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for x in iter(lambda:f.read(1048576),b''):h.update(x)
    return h.hexdigest()

def meta(p):
    s=p.stat();return {'sha256':sha(p),'size':s.st_size,'mode':s.st_mode&0o777,'uid':s.st_uid,'gid':s.st_gid,'atime_ns':s.st_atime_ns,'mtime_ns':s.st_mtime_ns}

def save(state):
    temp=OP/'install-manifest.json.tmp';temp.write_text(json.dumps(state,indent=2)+'\n');os.replace(temp,OP/'install-manifest.json')

def idle():
    for p in Path('/proc').glob('[0-9]*'):
        try:
            c=(p/'comm').read_text().strip()
            assert c not in ('nr-uesoftmodem','nr-softmodem','lte-uesoftmodem','lte-softmodem'),('Radio active',p.name)
            if c.startswith('python'):
                assert not any(Path(a.decode(errors='replace')).name=='radio_session.py' for a in (p/'cmdline').read_bytes().split(b'\0') if a),('Supervisor active',p.name)
            if c in ('ninja','make','cmake','cc1','cc1plus','ld','lto1'):
                cwd=(p/'cwd').resolve(strict=True)
                assert cwd!=R/'ran' and R/'ran' not in cwd.parents,('Owned build active',p.name)
        except (FileNotFoundError,ProcessLookupError):pass

def built():
    assert OP.parent==R/'private' and OP.resolve()==OP and not OP.is_symlink()
    manifest=OP/'manifest.json';assert sha(manifest)==BUILD_MANIFEST_SHA
    state=json.loads(manifest.read_text())
    assert state['status']=='isolated_built_not_installed' and state['operation']==str(OP)
    assert state['active_private_sync_archive_preserved']
    assert state['protected_unchanged'] and state['active_resync_logic_preserved'] and state['baseline_link_sha256']==BEFORE_MAIN
    for name,h in [('nr_prach.c',NEW_SOURCE),('oai_prach_linear_amp.h',NEW_HEADER),('nr-uesoftmodem',NEW_MAIN)]:
        path=OP/'stage'/name;assert path.resolve()==path and not path.is_symlink() and sha(path)==h
    assert sha(OP/'stage/libPHY_NR_UE.a')==state['candidate_archive_sha256']
    assert sha(OP/'stage/nr-ue.c.o')==state['resync_object_sha256']
    return state

def protected(state):
    for name,expected in state['protected'].items():
        p=Path(name)
        if p in (SOURCE,EXE):continue
        s=p.stat()
        assert sha(p)==expected['sha256'] and s.st_size==expected['size'] and s.st_mtime_ns==expected['mtime_ns'],('Protected change',name)
        assert s.st_mode&0o777==expected['mode'] and s.st_uid==expected['uid'] and s.st_gid==expected['gid'],('Protected metadata change',name)
    assert sha(LOWER)==LOWER_SHA

def inspect():
    idle();state=built();protected(state)
    assert SOURCE.resolve()==SOURCE and EXE.resolve()==EXE and not SOURCE.is_symlink() and not EXE.is_symlink()
    assert sha(SOURCE)==BEFORE_SOURCE and sha(EXE)==BEFORE_MAIN
    assert not HEADER.exists() and not HEADER.is_symlink(),'Header path already exists; refuse overwrite'
    assert not (OP/'install-manifest.json').exists() and not (OP/'before-install').exists(),'Already attempted install; inspect receipt/rollback'
    return {'status':'RF_off_install_plan_verified','operation':str(OP),'main_before':BEFORE_MAIN,'main_candidate':NEW_MAIN,
            'source_before':BEFORE_SOURCE,'source_candidate':NEW_SOURCE,'new_header':NEW_HEADER,
            'protected_unchanged':True,'RF_started':False,'production_changes':False,'default_amplitude':'original_prach_pdu_requested_dbm_coefficient', 'enabled_values':[32,64,128],
            'changes':[str(SOURCE),str(HEADER),str(EXE)],'production_archive_installed':False,
            'rollback':'Same helper --rollback --execute restores source/main exact metadata and removes only the matching new header.'}

def atomic(src,dst,metadata,restore_time):
    temp=dst.with_name(dst.name+'.prach-linear-new')
    assert not temp.exists() and not temp.is_symlink()
    try:
        with src.open('rb') as source,temp.open('xb') as target:shutil.copyfileobj(source,target)
        os.chown(temp,metadata['uid'],metadata['gid']);os.chmod(temp,metadata['mode'])
        os.replace(temp,dst)
        if restore_time:os.utime(dst,ns=(metadata['atime_ns'],metadata['mtime_ns']))
    finally:
        if temp.exists():temp.unlink()

def rollback(state=None):
    idle();original=built();protected(original)
    if state is None:state=json.loads((OP/'install-manifest.json').read_text())
    assert state['operation']==str(OP) and state['build_manifest_sha256']==BUILD_MANIFEST_SHA
    assert state['status'] in ('prepared','installing','installed_default_off_RF_off','failed_rollback_needed','rolled_back_exact')
    for path,old,new in [(SOURCE,BEFORE_SOURCE,NEW_SOURCE),(EXE,BEFORE_MAIN,NEW_MAIN)]:
        assert not path.is_symlink() and sha(path) in (old,new),('Foreign current file',str(path))
        backup=OP/'before-install'/path.name;assert sha(backup)==old and state['before'][str(path)]['sha256']==old
    if HEADER.exists() or HEADER.is_symlink():assert HEADER.is_file() and not HEADER.is_symlink() and sha(HEADER)==NEW_HEADER
    for path in (SOURCE,EXE):atomic(OP/'before-install'/path.name,path,state['before'][str(path)],True)
    if HEADER.exists():HEADER.unlink()
    for path,expected in [(SOURCE,BEFORE_SOURCE),(EXE,BEFORE_MAIN)]:
        assert sha(path)==expected
        actual=meta(path);before=state['before'][str(path)]
        assert all(actual[k]==before[k] for k in ('mode','uid','gid','mtime_ns','size'))
    assert not HEADER.exists();protected(original);idle()
    state.update(status='rolled_back_exact',rollback_unix=time.time(),RF_started=False)
    save(state);return state

def install():
    preview=inspect();original=built();idle()
    before=OP/'before-install';before.mkdir(mode=0o700,exist_ok=False)
    state={**preview,'status':'prepared','build_manifest_sha256':BUILD_MANIFEST_SHA,
           'before':{str(p):meta(p) for p in (SOURCE,EXE)},'header_existed_before':False}
    for p in (SOURCE,EXE):shutil.copy2(p,before/p.name)
    save(state)
    try:
        protected(original);idle();state['status']='installing';save(state)
        atomic(OP/'stage/nr_prach.c',SOURCE,state['before'][str(SOURCE)],False)
        atomic(OP/'stage/oai_prach_linear_amp.h',HEADER,state['before'][str(SOURCE)],False)
        atomic(OP/'stage/nr-uesoftmodem',EXE,state['before'][str(EXE)],False)
        assert sha(SOURCE)==NEW_SOURCE and sha(HEADER)==NEW_HEADER and sha(EXE)==NEW_MAIN
        protected(original);idle()
        state.update(status='installed_default_off_RF_off',installed_unix=time.time(),production_changes=True,
                     after={str(p):meta(p) for p in (SOURCE,HEADER,EXE)},protected_unchanged=True,
                     preserved_resync_source_sha256=original['resync_source_sha256'],preserved_resync_object_sha256=original['resync_object_sha256'])
        save(state);return state
    except BaseException as error:
        state.update(status='failed_rollback_needed',error=repr(error));save(state)
        try:state=rollback(state)
        except BaseException as rollback_error:state['rollback_error']=repr(rollback_error);save(state)
        raise

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--execute',action='store_true');parser.add_argument('--rollback',action='store_true');args=parser.parse_args()
    if args.rollback:
        assert args.execute,'Rollback requires --execute'
        result=rollback()
    else:result=install() if args.execute else inspect()
    print(json.dumps(result,indent=2))
