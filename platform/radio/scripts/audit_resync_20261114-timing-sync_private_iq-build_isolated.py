"""Guarded isolated sync-IQ candidate build. No install mode; never starts RF.

Default verifies the supplied inventory and reports a plan. --build writes only
a new private operation directory. Production source/object/archive/main and
all recorded dependencies remain unchanged. No Ninja build is executed.
"""
from pathlib import Path
import argparse,datetime,hashlib,json,os,shlex,shutil,subprocess,time

R=Path('/home/kong/fix_oran/hardware_migration_20261113')
B=R/'ran/build-dpdkrf';A=Path(__file__).resolve().parent
SOURCE=R/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c'
NRUE_SOURCE=R/'ran/executables/nr-ue.c'
NRUE_OBJECT=R/'backups/ue-cell-search-20261114T081852/stage/nr-ue.c.o'
NRUE_CACHE='CMakeFiles/nr-uesoftmodem.dir/executables/nr-ue.c.o'
MAIN_SHA='a2863eb67875193eab285b86802ce3d922c037f28e813604c98df57836e1332a'
NRUE_SHA='90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461'
NRUE_OBJECT_SHA='5b2bc88b7b807d01ebfadeae7777a94eea602c3661ef841d87bf1ee50f6c492d'
LOWER=R/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'
LOWER_SHA='60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'

def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def run(args,cwd=B,timeout=45):
    p=subprocess.run(args,cwd=cwd,capture_output=True,text=True,timeout=timeout)
    assert p.returncode==0,{'argv':args,'exit':p.returncode,'stderr':p.stderr[-3000:]}
    return p.stdout

def save(path,value):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,indent=2)+'\n');os.replace(tmp,path)

def idle():
    for p in Path('/proc').glob('[0-9]*'):
        try:
            name=(p/'comm').read_text().strip()
            assert name not in ('nr-uesoftmodem','nr-softmodem','lte-softmodem','lte-uesoftmodem'),('radio_active',p.name)
            if name.startswith('python'):
                args=(p/'cmdline').read_bytes().split(b'\0')
                assert not any(Path(a.decode(errors='replace')).name=='radio_session.py' for a in args if a),('radio_supervisor',p.name)
            if name in ('ninja','make','cmake','cc1','cc1plus','ld','lto1'):
                cwd=(p/'cwd').resolve(strict=True)
                assert cwd!=R/'ran' and R/'ran' not in cwd.parents,('concurrent_build',p.name)
        except (FileNotFoundError,ProcessLookupError):pass

def protected(inventory):
    for name,expected in inventory['protected'].items():
        p=Path(name);s=p.stat()
        assert sha(p)==expected['sha256'],('protected_hash',name)
        assert s.st_size==expected['size'] and s.st_mtime_ns==expected['mtime_ns'],('protected_stat',name)
        assert s.st_mode&0o777==expected['mode'] and s.st_uid==expected['uid'] and s.st_gid==expected['gid'],('protected_metadata',name)
    assert sha(LOWER)==LOWER_SHA,'Lower driver changed'
    assert sha(NRUE_SOURCE)==NRUE_SHA and sha(NRUE_OBJECT)==NRUE_OBJECT_SHA
    assert sha(B/'nr-uesoftmodem')==MAIN_SHA

def inspect():
    idle()
    raw=json.loads((A/'build-inventory.json').read_text());assert raw['exit']==0
    inv=raw['result'];assert inv['status']=='read_only_RF_off'
    manifest=json.loads((A/'candidate-manifest.json').read_text())
    for name,h in manifest['assets'].items():
        assert Path(name).name==name and sha(A/name)==h,('asset_changed',name)
    assert sha(SOURCE)==manifest['source_before_sha256']
    protected(inv)
    cmds=run(['ninja','-t','commands','nr-uesoftmodem']).splitlines()
    assert inv['compile'] in cmds and inv['link'] in cmds,'Actual command changed'
    assert run(['ar','t','libPHY_NR_UE.a']).splitlines()==inv['archive_members']
    assert inv['archive_members'].count('nr_initial_sync.c.o')==1
    return inv,manifest

def compile_args(inv,src,obj):
    args=shlex.split(inv['compile'])
    assert args[0]=='/usr/bin/cc' and not any(s in args for s in ('&&',';','|','>','<'))
    for flag in ('-c','-o','-MF','-MT'):assert args.count(flag)==1
    assert args[args.index('-c')+1]==str(SOURCE)
    assert args[args.index('-o')+1]==inv['object']
    assert args.count('-DNR_UE_CAPABILITY_SLOT_RX_TO_TX=3')==1
    for flag,value in [('-c',src),('-o',obj),('-MF',str(obj)+'.d'),('-MT',obj)]:args[args.index(flag)+1]=str(value)
    # Preserve the original quoted-header lookup when source is copied to stage.
    args[1:1]=['-iquote',str(SOURCE.parent)]
    return args

def link_args(inv,stage,archive,output):
    args=shlex.split(inv['link'])
    assert args[:3]==[':','&&','/usr/bin/c++'] and args[-2:]==['&&',':']
    args=args[2:-2]
    assert not any(s in args for s in ('&&',';','|','>','<'))
    assert args.count(NRUE_CACHE)==args.count('libPHY_NR_UE.a')==args.count('-o')==1
    assert args[args.index('-o')+1]=='nr-uesoftmodem'
    args[args.index(NRUE_CACHE)]=str(stage/'nr-ue.c.o')
    args[args.index('libPHY_NR_UE.a')]=str(archive)
    args[args.index('-o')+1]=str(output)
    return args

def bounded_command(operation,label,args,timeout=180,env=None):
    command=['nice','-n','19','taskset','-c','0']+list(args)
    with (operation/(label+'.log')).open('w') as log:
        p=subprocess.run(command,cwd=B,stdout=log,stderr=subprocess.STDOUT,timeout=timeout,env=env)
    assert p.returncode==0,{'command':label,'exit':p.returncode,'log':str(operation/(label+'.log'))}
    return {'argv':command,'exit':p.returncode,'log_sha256':sha(operation/(label+'.log'))}

def compare_baseline_text(original,rebuilt,stage):
    def sections(p):
        text=run(['objdump','-h',str(p)])
        return [line.split()[1] for line in text.splitlines() if len(line.split())>2 and line.split()[0].isdigit() and line.split()[1].startswith('.text')]
    a=sections(original);assert a==sections(rebuilt)
    rows={}
    for index,section in enumerate(a):
        x=stage/f'original-text-{index}.bin';y=stage/f'rebuilt-text-{index}.bin'
        run(['objcopy','--dump-section',section+'='+str(x),str(original),str(stage/'original-section-copy.o')])
        run(['objcopy','--dump-section',section+'='+str(y),str(rebuilt),str(stage/'rebuilt-section-copy.o')])
        assert x.read_bytes()==y.read_bytes(),('Baseline_instruction_difference',section)
        rows[section]={'bytes':x.stat().st_size,'sha256':sha(x)}
    assert rows,'No text sections found'
    return rows

def build():
    inv,assets=inspect()
    operation=R/'private'/('ue-sync-private-iq-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S'))
    operation.mkdir(exist_ok=False,mode=0o700)
    stage=operation/'stage';stage.mkdir();base=operation/'baseline';base.mkdir()
    state={'status':'prepared','operation':str(operation),'RF_started':False,'production_changes':False,
           'production_main_before':MAIN_SHA,'resync_source_sha256':NRUE_SHA,'resync_object_sha256':NRUE_OBJECT_SHA,
           'source_before_sha256':assets['source_before_sha256'],'source_candidate_sha256':assets['source_candidate_sha256'],
           'assets':assets['assets'],'protected':inv['protected'],'lower_sha256':LOWER_SHA,'commands':[]}
    save(operation/'manifest.json',state)
    try:
        for name in ('nr_initial_sync.c','oai_sync_private_iq.h','scale_fixture.c'):shutil.copyfile(A/name,stage/name)
        shutil.copyfile(SOURCE,base/'nr_initial_sync.c')
        shutil.copyfile(NRUE_OBJECT,stage/'nr-ue.c.o')
        assert sha(stage/'nr-ue.c.o')==NRUE_OBJECT_SHA
        fixture=stage/'scale_fixture'
        state['commands'].append(bounded_command(operation,'fixture-compile',['/usr/bin/cc','-O1','-g','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-omit-frame-pointer',str(stage/'scale_fixture.c'),'-o',str(fixture)]))
        env=os.environ.copy();env.update(ASAN_OPTIONS='detect_leaks=1:abort_on_error=1',UBSAN_OPTIONS='halt_on_error=1')
        state['commands'].append(bounded_command(operation,'fixture-run',[str(fixture)],timeout=30,env=env))
        state['fixture']=json.loads((operation/'fixture-run.log').read_text())
        assert state['fixture']['status']=='passed' and state['fixture']['checks']==66049
        state['commands'].append(bounded_command(operation,'baseline-compile',compile_args(inv,base/'nr_initial_sync.c',base/'nr_initial_sync.c.o')))
        state['baseline_text_equivalence']=compare_baseline_text(B/inv['object'],base/'nr_initial_sync.c.o',base)
        state['commands'].append(bounded_command(operation,'baseline-link',link_args(inv,stage,B/'libPHY_NR_UE.a',base/'nr-uesoftmodem')))
        state['baseline_link_sha256']=sha(base/'nr-uesoftmodem')
        assert state['baseline_link_sha256']==MAIN_SHA,'Baseline isolated link does not reproduce active resync main'
        state['commands'].append(bounded_command(operation,'candidate-compile',compile_args(inv,stage/'nr_initial_sync.c',stage/'nr_initial_sync.c.o')))
        archive=stage/'libPHY_NR_UE.a';shutil.copyfile(B/'libPHY_NR_UE.a',archive)
        state['commands'].append(bounded_command(operation,'archive-replace',['ar','r',str(archive),str(stage/'nr_initial_sync.c.o')]))
        state['commands'].append(bounded_command(operation,'archive-index',['ranlib',str(archive)]))
        members=run(['ar','t',str(archive)]).splitlines();assert members==inv['archive_members']
        member_rows={}
        for member in members:
            before=subprocess.check_output(['ar','p',str(B/'libPHY_NR_UE.a'),member],timeout=30)
            after=subprocess.check_output(['ar','p',str(archive),member],timeout=30)
            if member=='nr_initial_sync.c.o':assert after==(stage/'nr_initial_sync.c.o').read_bytes()
            else:assert before==after,('Foreign_archive_member_changed',member)
            member_rows[member]={'before':hashlib.sha256(before).hexdigest(),'after':hashlib.sha256(after).hexdigest()}
        state['archive_members']=member_rows
        exe=stage/'nr-uesoftmodem'
        state['commands'].append(bounded_command(operation,'candidate-link',link_args(inv,stage,archive,exe)))
        ldd=run(['ldd','-r',str(exe)],timeout=45)
        assert 'undefined symbol' not in ldd and 'not found' not in ldd
        state['candidate_ldd_r']=ldd
        strings=run(['strings',str(exe)])
        assert 'SYNC REQ: cell selection keeps dl' in strings and 'Targeted synchronization requires configured DL/UL PointA' in strings
        assert 'DPDKRF_UE_SYNC_IQ_GAIN gain=2 samples=' in strings
        state.update(candidate_main_sha256=sha(exe),candidate_archive_sha256=sha(archive),
                     candidate_object_sha256=sha(stage/'nr_initial_sync.c.o'),candidate_header_sha256=sha(stage/'oai_sync_private_iq.h'),
                     active_resync_logic_preserved=True,full_ninja_executed=False)
        protected(inv);idle()
        state.update(status='isolated_built_not_installed',protected_unchanged=True,finished_unix=time.time())
        save(operation/'manifest.json',state)
        return state
    except BaseException as e:
        state.update(status='failed_not_installed',error=repr(e),finished_unix=time.time())
        try:protected(inv);state['protected_unchanged']=True
        except BaseException as pe:state['protected_unchanged']=False;state['protection_error']=repr(pe)
        save(operation/'manifest.json',state)
        return state

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--build',action='store_true');a=p.parse_args()
    if a.build:
        state=build();print(json.dumps(state,indent=2))
        raise SystemExit(0 if state['status']=='isolated_built_not_installed' else 2)
    else:
        i,m=inspect();print(json.dumps({'status':'inspected_RF_off_no_mutation','active_main':MAIN_SHA,'candidate_source':m['source_candidate_sha256'],'resync_object':str(NRUE_OBJECT),'protected_files':len(i['protected']),'install_supported':False},indent=2))
