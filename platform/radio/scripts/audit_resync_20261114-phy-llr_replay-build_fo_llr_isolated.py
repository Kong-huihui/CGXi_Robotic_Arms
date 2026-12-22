"""RF-off only, isolated one-TU FO+LLR main build. Default is read-only plan.

Never invokes a Ninja build, installs files, starts RF or changes registries.
Uses the sealed FO link inputs rather than stale production archives. A failed
build leaves its private evidence directory and verifies production unchanged.
"""
from pathlib import Path
import argparse, datetime, hashlib, json, os, shlex, shutil, subprocess, time

A = Path(__file__).resolve().parent
R = Path('/home/kong/fix_oran/hardware_migration_20261113')
B = R/'ran/build-dpdkrf'
FO = R/'private/ue-fo-continuous-20261114T110659/stage'
SOURCE = R/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'
SOURCE_SHA = '6f157fc0d39157f0b78a14762b20d6ceab07eafba5ddc9d7db087f721267ee00'
CANDIDATE_SHA = '4da3d0604e82c53ea1e14552642f9fd810f1e66b69d69f37935eb8388bab4e50'
HEADER_SHA = '3f38666947b2e8bec277423ebc5c644cf94efdbbc823dc1c108d28b13c763ab3'
OLD_MAIN = '465b03211cd612307e9a77dcd2ba30d5cadf1b5c662ba47b2d21ca8b79b7d32a'
FO_MAIN = 'f249c835981052c4b947b0bee14e8b9fdd78633381222eb30dd619102c62bf38'
LOWER_SHA = '60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'
LDPC_SHA = '1d44cd37714273e53a18428654c776df945536c8ccf40e6f91f1656223a53af5'
SEALED = {'nr-ue.c.o':'5b2bc88b7b807d01ebfadeae7777a94eea602c3661ef841d87bf1ee50f6c492d',
          'libPHY_NR_UE.a':'c3c383bcb8efb4768891ec1677a48bfc083a21f6fd1eea2d9f2765dbb9d918d7',
          'libnr_phy_common.a':'eb4511b81c358aeb0931fa6c39b9e07d4345a1140570e40a5a6d71c2a2619164',
          'nr-uesoftmodem':FO_MAIN}
MEMBER = 'nr_dlsch_decoding.c.o'
NRUE_LINK = 'CMakeFiles/nr-uesoftmodem.dir/executables/nr-ue.c.o'
COMMON_LINK = 'openair1/PHY/nr_phy_common/libnr_phy_common.a'

def need(ok, why):
    if not ok: raise ValueError(why)

def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def run(args, cwd=B, timeout=45, binary=False):
    p=subprocess.run(list(map(str,args)),cwd=cwd,capture_output=True,text=not binary,timeout=timeout)
    need(p.returncode==0,{'argv':list(map(str,args)),'exit':p.returncode,'stderr':str(p.stderr)[-2000:]})
    return p.stdout

def snapshot(path):
    p=Path(path);s=p.stat()
    return {'sha256':sha(p),'size':s.st_size,'mode':s.st_mode&0o777,'uid':s.st_uid,'gid':s.st_gid,'mtime_ns':s.st_mtime_ns}

def idle():
    for p in Path('/proc').glob('[0-9]*'):
        try:
            name=(p/'comm').read_text().strip()
            need(name not in ('nr-uesoftmodem','nr-softmodem','lte-softmodem','lte-uesoftmodem'), 'Active radio '+p.name)
            cmd=(p/'cmdline').read_bytes().split(b'\0')
            need(not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in cmd if x), 'Radio supervisor '+p.name)
            if name in ('ninja','make','cmake','cc1','cc1plus','ld','lto1'):
                cwd=(p/'cwd').resolve(strict=True)
                need(cwd!=R/'ran' and R/'ran' not in cwd.parents,'Concurrent production build '+p.name)
        except (FileNotFoundError,ProcessLookupError):pass

def parse_compile(line):
    args=shlex.split(line)
    need(args[0]=='/usr/bin/cc' and not set(args)&{'&&',';','|','>','<'},'Unsupported compiler command')
    for flag in ('-c','-o','-MF','-MT'):need(args.count(flag)==1,'Compiler flag '+flag)
    need(args[args.index('-c')+1]==str(SOURCE),'Wrong TU')
    need(args.count('-DNR_UE_CAPABILITY_SLOT_RX_TO_TX=3')==1,'Pipeline must remain3')
    obj=args[args.index('-o')+1]
    need(Path(obj).name==MEMBER and not Path(obj).is_absolute() and '..' not in Path(obj).parts,'Unexpected object')
    return args,obj

def compile_args(args,src,obj,include):
    out=list(args)
    for flag,value in (('-c',src),('-o',obj),('-MF',str(obj)+'.d'),('-MT',obj)):out[out.index(flag)+1]=str(value)
    out[1:1]=['-iquote',str(SOURCE.parent),'-I',str(include)]
    return out

def parse_link(line):
    args=shlex.split(line)
    need(args[:3]==[':','&&','/usr/bin/c++'] and args[-2:]==['&&',':'],'Unsupported link envelope')
    args=args[2:-2]
    need(not set(args)&{'&&',';','|','>','<'},'Shell in link command')
    for token in (NRUE_LINK,'libPHY_NR_UE.a',COMMON_LINK,'-o'):need(args.count(token)==1,'Link input '+token)
    need(args[args.index('-o')+1]=='nr-uesoftmodem','Unexpected link output')
    return args

def link_args(args,stage,phy,output):
    out=list(args)
    for old,new in ((NRUE_LINK,stage/'nr-ue.c.o'),('libPHY_NR_UE.a',phy),(COMMON_LINK,stage/'libnr_phy_common.a')):out[out.index(old)]=str(new)
    out[out.index('-o')+1]=str(output)
    return out

def inspect(active_main,reference_inventory):
    idle();need(active_main in (OLD_MAIN,FO_MAIN),'Unreviewed active main')
    inv=json.loads(Path(reference_inventory).read_text())['result']
    need(sha(B/'nr-uesoftmodem')==active_main,'Active main changed')
    need(sha(SOURCE)==SOURCE_SHA,'Capture TU baseline changed')
    need(sha(A/'capture_preview/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c')==CANDIDATE_SHA,'Candidate TU changed')
    need(sha(A/'nr_private_llr_capture.h')==HEADER_SHA,'Capture header changed')
    for name,digest in SEALED.items():need(sha(FO/name)==digest,'Sealed FO input changed '+name)
    need(sha(B/'libldpc.so')==LDPC_SHA,'Actual decoder library changed')
    lower=R/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'
    need(sha(lower)==LOWER_SHA,'Lower library changed')
    commands=run(['ninja','-t','commands','nr-uesoftmodem']).splitlines()
    lines=[line for line in commands if (' -c '+str(SOURCE)) in line]
    need(len(lines)==1 and inv['link'] in commands,'Actual compile/link graph mismatch')
    compiler,obj=parse_compile(lines[0]);link=parse_link(inv['link'])
    # Previous sealed guards cover the link cache and dependencies. Only the
    # explicitly installed FO main/TU may differ; never silently accept others.
    exceptions={str(B/'nr-uesoftmodem'):active_main}
    if active_main==FO_MAIN:
        exceptions[str(R/'ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c')]='feee4e24bb0ac589d9b602cbc1a7822fef4240f05bd08fa13771b70fba4a1d29'
    paths=set(inv['protected'])|{str(SOURCE),str(lower),str(B/obj)}|{str(FO/name) for name in SEALED}
    for path,prior in inv['protected'].items():need(sha(path)==exceptions.get(path,prior['sha256']),'Sealed dependency changed '+path)
    deps=run(['ninja','-t','deps',obj])
    for line in deps.splitlines():
        if line.startswith('    ') and line.strip():
            dep=Path(line.strip());paths.add(str(dep if dep.is_absolute() else B/dep))
    paths|={str(A/'nr_private_llr_capture.h'),str(A/'capture_preview/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'),str(Path(reference_inventory).resolve())}
    protected={str(Path(p).resolve()):snapshot(p) for p in sorted(paths)}
    members=run(['ar','t',FO/'libPHY_NR_UE.a']).splitlines()
    need(len(members)==43 and members.count(MEMBER)==1 and len(set(members))==43,'Unexpected PHY archive')
    return {'compiler':compiler,'link':link,'object':obj,'protected':protected,'members':members,'active_main':active_main}

def unchanged(protected):
    for path,expected in protected.items():need(snapshot(path)==expected,'Protected file mutated '+path)

def save(path,value):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,indent=2)+'\n');os.replace(tmp,path)

def text_sections(original,rebuilt,stage):
    def names(path):return [r.split()[1] for r in run(['objdump','-h',path]).splitlines() if len(r.split())>2 and r.split()[0].isdigit() and r.split()[1].startswith('.text')]
    sections=names(original);need(sections and sections==names(rebuilt),'Baseline text section mismatch');proof={}
    for i,section in enumerate(sections):
        a=stage/f'original-{i}.bin';b=stage/f'rebuilt-{i}.bin'
        run(['objcopy','--dump-section',section+'='+str(a),original,stage/'original-copy.o'])
        run(['objcopy','--dump-section',section+'='+str(b),rebuilt,stage/'rebuilt-copy.o'])
        need(a.read_bytes()==b.read_bytes(),'Baseline compiler instructions changed '+section);proof[section]=sha(a)
    return proof

def build(info):
    op=R/'private'/('ue-fo-llr-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S'))
    op.mkdir(mode=0o700,exist_ok=False);stage=op/'stage';stage.mkdir();base=op/'baseline';base.mkdir()
    state={'status':'prepared','RF_started':False,'production_changes':False,'operation':str(op),'active_main':info['active_main'],
           'baseline_link_expected':FO_MAIN,'protected':info['protected'],'commands':[],'source_before_sha256':SOURCE_SHA,
           'source_candidate_sha256':CANDIDATE_SHA,'header_sha256':HEADER_SHA,'decoder_library_sha256':LDPC_SHA}
    def cmd(label,args,timeout=180):
        argv=['nice','-n','19','taskset','-c','0']+list(map(str,args))
        with (op/(label+'.log')).open('w') as log:r=subprocess.run(argv,cwd=B,stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
        state['commands'].append({'label':label,'argv':argv,'exit':r.returncode,'log_sha256':sha(op/(label+'.log'))})
        need(r.returncode==0,'Build failed '+label)
    try:
        for name in ('nr-ue.c.o','libnr_phy_common.a','libPHY_NR_UE.a'):shutil.copyfile(FO/name,stage/name)
        include=stage/'include/common/utils/nr';include.mkdir(parents=True)
        shutil.copyfile(A/'nr_private_llr_capture.h',include/'nr_private_llr_capture.h')
        shutil.copyfile(SOURCE,base/'nr_dlsch_decoding.c')
        shutil.copyfile(A/'capture_preview/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c',stage/'nr_dlsch_decoding.c')
        original=base/'original.o';original.write_bytes(run(['ar','p',FO/'libPHY_NR_UE.a',MEMBER],binary=True))
        cmd('baseline-compile',compile_args(info['compiler'],base/'nr_dlsch_decoding.c',base/MEMBER,stage/'include'))
        state['baseline_text']=text_sections(original,base/MEMBER,base)
        cmd('baseline-link',link_args(info['link'],stage,stage/'libPHY_NR_UE.a',base/'nr-uesoftmodem'))
        need(sha(base/'nr-uesoftmodem')==FO_MAIN,'Three-input baseline link did not reproduce f249')
        state['baseline_link_sha256']=FO_MAIN
        cmd('candidate-compile',compile_args(info['compiler'],stage/'nr_dlsch_decoding.c',stage/MEMBER,stage/'include'))
        cmd('archive-replace',['ar','r',stage/'libPHY_NR_UE.a',stage/MEMBER]);cmd('archive-index',['ranlib',stage/'libPHY_NR_UE.a'])
        need(run(['ar','t',stage/'libPHY_NR_UE.a']).splitlines()==info['members'],'Archive ordering changed')
        proof={}
        for member in info['members']:
            before=run(['ar','p',FO/'libPHY_NR_UE.a',member],binary=True);after=run(['ar','p',stage/'libPHY_NR_UE.a',member],binary=True)
            need(after==(stage/MEMBER).read_bytes() if member==MEMBER else before==after,'Foreign member changed '+member)
            proof[member]={'before':hashlib.sha256(before).hexdigest(),'after':hashlib.sha256(after).hexdigest()}
        state['archive_members']=proof
        cmd('candidate-link',link_args(info['link'],stage,stage/'libPHY_NR_UE.a',stage/'nr-uesoftmodem'))
        ldd=run(['ldd','-r',stage/'nr-uesoftmodem']);need('undefined symbol' not in ldd and 'not found' not in ldd,'Unresolved dependency')
        strings=run(['strings',stage/'nr-uesoftmodem'])
        for marker in ('PRIVATE_LLR_STATUS ready=1','FO_PHASE_CONTINUOUS_INIT mode=1','DPDKRF_PRACH_LINEAR_AMP','DPDKRF_UE_SYNC_IQ_GAIN gain=2','SYNC REQ: cell selection keeps dl'):need(marker in strings,'Missing preserved marker '+marker)
        state.update(candidate_main_sha256=sha(stage/'nr-uesoftmodem'),candidate_ldd_r=ldd,
          link_overrides={str(stage/name):sha(stage/name) for name in ('nr-ue.c.o','libPHY_NR_UE.a','libnr_phy_common.a')},
          full_ninja_executed=False,default_capture_enabled=False,changed_archive_members=[MEMBER])
        unchanged(info['protected']);idle();state.update(status='isolated_built_not_installed',protected_unchanged=True)
    except BaseException as exc:
        state.update(status='failed_not_installed',error=repr(exc))
        try:unchanged(info['protected']);state['protected_unchanged']=True
        except BaseException as pe:state.update(protected_unchanged=False,protection_error=repr(pe))
    state['finished_unix']=time.time();save(op/'manifest.json',state);return state

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--active-main',required=True,choices=[OLD_MAIN,FO_MAIN])
    p.add_argument('--fo-inventory',required=True);p.add_argument('--build',action='store_true');a=p.parse_args()
    info=inspect(a.active_main,a.fo_inventory)
    if a.build:
        state=build(info);print(json.dumps(state));raise SystemExit(0 if state['status']=='isolated_built_not_installed' else 2)
    print(json.dumps({'status':'inspected_no_mutation','active_main':a.active_main,'baseline_link_expected':FO_MAIN,'protected_files':len(info['protected']),
                      'changed_member':MEMBER,'install_supported':False,'RF_started':False}))
