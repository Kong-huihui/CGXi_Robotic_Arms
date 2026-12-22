"""Read-only inspect by default; --build creates a private UL diagnostic candidate, never installs or starts RF."""
import argparse, datetime, hashlib, json, os, shlex, shutil, subprocess
from pathlib import Path
A=Path(__file__).resolve().parent
R=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113');B=R/'ran/build-dpdkrf'
MAIN='8caa7fc67ffd2a29686c7ceced9878a3efc619877ce6a581fa259f87ad9c57a8'
LOWER='997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8'
def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for x in iter(lambda:f.read(1024*1024),b''):h.update(x)
    return h.hexdigest()
def save(p,v):p.write_text(json.dumps(v,indent=2)+'\n')
def run(argv,timeout=30):
    p=subprocess.run(argv,cwd=B,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
    assert p.returncode==0,(argv[0],p.returncode,p.stderr.decode(errors='replace')[-2000:])
    return p.stdout
def idle():
    for p in Path('/proc').glob('[0-9]*'):
        try:
            comm=(p/'comm').read_text().strip()
            assert comm not in ('nr-softmodem','nr-uesoftmodem','lte-softmodem','lte-uesoftmodem'),('RF_active',p.name)
            if comm.startswith('python'):
                assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (p/'cmdline').read_bytes().split(b'\0') if x),('RF_supervisor',p.name)
        except (FileNotFoundError,ProcessLookupError):pass
def snap(paths):
    out={}
    for p in paths:
        p=Path(p).resolve();s=p.stat()
        out[str(p)]={'sha256':sha(p),'mode':s.st_mode,'uid':s.st_uid,'gid':s.st_gid,'size':s.st_size,'mtime_ns':s.st_mtime_ns}
    return out
def command(op,label,args,timeout=180,env=None):
    argv=['nice','-n','19','taskset','-c','0']+list(map(str,args))
    with (op/(label+'.log')).open('wb') as log:
        p=subprocess.run(argv,cwd=B,stdout=log,stderr=subprocess.STDOUT,timeout=timeout,env=env)
    assert p.returncode==0,{'label':label,'exit':p.returncode,'log':str(op/(label+'.log'))}
    return {'label':label,'argv':argv,'exit':0,'log_sha256':sha(op/(label+'.log'))}
def main(build):
    idle();inv=json.loads((A/'build-inventory.json').read_text());asset=json.loads((A/'candidate-manifest.json').read_text())
    src=Path(inv['source']);obj=B/inv['object'];arc=B/inv['archive']
    assert sha(B/'nr-softmodem')==MAIN and sha(R/'driver-source/OAI_IF/libdpdkrf.so')==LOWER
    for p,h in [(src,inv['source_sha256']),(obj,inv['object_sha256']),(arc,inv['archive_sha256']),
                (A/'gNB_scheduler_ulsch.c',asset['source_candidate_sha256']),(A/'oai_ul_outcome_diag.h',asset['header_sha256'])]:assert sha(p)==h,str(p)
    cmds=run(['ninja','-t','commands','nr-softmodem']).decode().splitlines()
    assert inv['compile'] in cmds and inv['archive_command'] in cmds and cmds[-1]==inv['link']
    link=shlex.split(inv['link']);assert link[:3]==[':','&&','/usr/bin/c++'] and link[-2:]==['&&',':'];link=link[2:-2]
    assert not set(link)&{'&&',';','|','>','<'} and link.count('-o')==link.count(inv['archive'])==1
    assert link[link.index('-o')+1]=='nr-softmodem'
    ca=shlex.split(inv['compile']);assert ca[:2]==['/usr/bin/ccache','/usr/bin/cc'];ca=ca[1:]
    for f in ('-c','-o','-MF','-MT'):assert ca.count(f)==1
    assert ca[ca.index('-c')+1]==str(src) and ca[ca.index('-o')+1]==inv['object']
    paths=[src,obj,arc,B/'nr-softmodem',B/'CMakeCache.txt',B/'build.ninja',B/'.ninja_log',B/'.ninja_deps',R/'driver-source/OAI_IF/libdpdkrf.so']
    paths += [B/x for x in link if not x.startswith('-') and x.endswith(('.a','.o','.so')) and (B/x).is_file()]
    paths += [x for x in B.glob('*.so*') if x.is_file()]
    before=snap(paths)
    if not build:
        print(json.dumps({'status':'inspect_passed_RF_off','main':MAIN,'source':inv['source_sha256'],'protected_count':len(before)}));return
    op=R/'private'/('gnb-ul-outcome-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S'));op.mkdir(mode=0o700)
    stage=op/'stage';stage.mkdir();state={'status':'building','operation':str(op),'production_changes':False,'RF_started':False,'protected':before,'commands':[],'candidate_assets':asset}
    save(op/'built-manifest.json',state)
    try:
        shutil.copy2(A/'gNB_scheduler_ulsch.c',stage/'gNB_scheduler_ulsch.c');shutil.copy2(A/'oai_ul_outcome_diag.h',stage/'oai_ul_outcome_diag.h')
        baseline=link.copy();baseline[baseline.index('-o')+1]=str(op/'baseline-nr-softmodem')
        state['commands'].append(command(op,'baseline-link',baseline));assert sha(op/'baseline-nr-softmodem')==MAIN,'Baseline link differs'
        state['baseline_link_sha256']=MAIN
        candidate_obj=stage/'gNB_scheduler_ulsch.c.o'
        for f,v in [('-c',stage/'gNB_scheduler_ulsch.c'),('-o',candidate_obj),('-MF',str(candidate_obj)+'.d'),('-MT',candidate_obj)]:ca[ca.index(f)+1]=str(v)
        ca[1:1]=['-iquote',str(src.parent),'-I',str(stage)]
        state['commands'].append(command(op,'candidate-compile',ca))
        candidate_arc=stage/inv['archive'];shutil.copy2(arc,candidate_arc)
        members=run(['ar','t',str(arc)]).decode().splitlines();assert members.count(candidate_obj.name)==1 and len(members)==len(set(members))
        state['commands'].append(command(op,'archive-replace',['ar','r',candidate_arc,candidate_obj]))
        assert run(['ar','t',str(candidate_arc)]).decode().splitlines()==members
        changed=[]
        for m in members:
            if run(['ar','p',str(arc),m]) != run(['ar','p',str(candidate_arc),m]):changed.append(m)
        assert changed==[candidate_obj.name];state['changed_archive_members']=changed;state['unchanged_archive_members']=len(members)-1
        newlink=link.copy();newlink[newlink.index(inv['archive'])]=str(candidate_arc);newlink[newlink.index('-o')+1]=str(stage/'nr-softmodem')
        state['commands'].append(command(op,'candidate-link',newlink))
        state['commands'].append(command(op,'fixture-compile',['cc','-std=c11','-Wall','-Werror','-O1','-fsanitize=address,undefined','-fno-omit-frame-pointer','-I',stage,A/'fixture.c','-o',op/'fixture']))
        for mode in ('0','1'):
            env=dict(os.environ,OAI_UL_OUTCOME_DIAG=mode,ASAN_OPTIONS='detect_leaks=1:halt_on_error=1');state['commands'].append(command(op,'fixture-'+mode,[op/'fixture'],30,env))
        assert (op/'fixture-0.log').read_text()==''
        ft=(op/'fixture-1.log').read_text();assert ft.count('OAI_UL_OUTCOME_INIT ')==1 and ft.count('OAI_UL_OUTCOME_FINAL ')==1 and 'failures_saved=100 successes_saved=40' in ft
        assert ft.count('kind=fail ')==100 and ft.count('kind=success_phase ')==40
        state['commands'].append(command(op,'ldd-r',['ldd','-r',stage/'nr-softmodem']))
        assert 'undefined symbol' not in (op/'ldd-r.log').read_text() and 'not found' not in (op/'ldd-r.log').read_text()
        state.update(status='isolated_built_not_installed',main_sha256=sha(stage/'nr-softmodem'),object_sha256=sha(candidate_obj),archive_sha256=sha(candidate_arc),source_sha256=sha(stage/'gNB_scheduler_ulsch.c'),header_sha256=sha(stage/'oai_ul_outcome_diag.h'),fixture_checks='7000 valid callbacks, 3 invalid bounds; OFF silent; ON bounded 100 failure/40 success; ASan+UBSan')
    except BaseException as exc:
        state.update(status='failed_not_installed',error=str(exc));raise
    finally:
        state['protected_unchanged']=snap(paths)==before
        save(op/'built-manifest.json',state)
        assert state['protected_unchanged'],'Production inputs changed'
        print(json.dumps({'status':state['status'],'operation':str(op),'main_sha256':state.get('main_sha256'),'protected_unchanged':state['protected_unchanged']}))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--build',action='store_true');main(p.parse_args().build)
