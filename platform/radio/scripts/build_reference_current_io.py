"""Prepare/build a separate reference-ABI/current-I/O adapter overlay on gNB.

Default is a read-only plan. --execute is for the parent's RF-off window only.
Never modifies a reference/own source tree, original object, library, or binary.
UE current-source-dir must first be an exact snapshot from the own UE adapter
directory, including local helper headers. Output is never deployed to UE here.
"""
from pathlib import Path
import argparse,hashlib,json,os,re,shlex,subprocess

ROOT=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')

def parse_commands(commands,repo,build,output):
    lines=commands.splitlines()
    compile_lines=[line for line in lines if ' -c ' in line and str(repo/'radio/DPDKRF/dpdkrf_oai.c') in line]
    link_lines=[line for line in lines if ' -shared ' in line and ' -o liboai_dpdkrfdevif.so ' in line]
    assert len(compile_lines)==len(link_lines)==1,'Unexpected target command set'
    c=shlex.split(compile_lines[0]);l=shlex.split(link_lines[0])
    if Path(c[0]).name=='ccache':c=c[1:]
    assert c[c.index('-c')+1]==str(repo/'radio/DPDKRF/dpdkrf_oai.c')
    old_object=c[c.index('-o')+1]
    assert old_object=='radio/DPDKRF/CMakeFiles/oai_dpdkrfdevif.dir/dpdkrf_oai.c.o'
    assert l[:2]==[':','&&']
    first_end=l.index('&&',2)
    l=l[2:first_end] # No cd, post-build symlink, shell operator, or Ninja build.
    assert l.count(old_object)==1 and l[l.index('-o')+1]=='liboai_dpdkrfdevif.so'
    for option,value in [('-o',str(output/'adapter.o')),('-MT',str(output/'adapter.o')),
                         ('-MF',str(output/'adapter.d')),('-c',str(output/'source/dpdkrf_oai.c'))]:
        assert c.count(option)==1
        c[c.index(option)+1]=value
    # The final CPU option must override imported DPDK's -march=corei7.
    c+=['-march=haswell','-mno-avx512f','-g']
    l[l.index('-o')+1]=str(output/'loader/liboai_dpdkrfdevif.so')
    l[l.index(old_object)]=str(output/'adapter.o')
    paths=[i for i,v in enumerate(l) if v.startswith('-Wl,-rpath,')]
    assert len(paths)==1
    l[paths[0]]='-Wl,-rpath,$ORIGIN'
    assert all(v not in ['&&',';','|','>','<'] for v in c+l)
    assert str(repo/'radio/COMMON') in [x[2:] for x in c if x.startswith('-I')]
    assert not any('/ran/' in x and x.startswith('-I') for x in c)
    return c,l

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def protected_files(repo,build):
    paths=[repo/'radio/DPDKRF/dpdkrf_oai.c',repo/'radio/DPDKRF/dpdkrf_oai.h',
           repo/'radio/DPDKRF/dpdkrf_if.h',repo/'radio/COMMON/common_lib.h',
           repo/'openair1/PHY/impl_defs_top.h',build/'build.ninja']
    paths += [x for x in build.iterdir() if x.is_file() and
              (x.name in ['nr-softmodem','nr-uesoftmodem'] or x.suffix=='.so')]
    return {str(x):digest(x) for x in paths if x.exists()}

def source_snapshot(source_dir):
    result={};pending=['dpdkrf_oai.c']
    while pending:
        name=pending.pop()
        if name in result:continue
        path=(source_dir/name).resolve()
        assert path.is_relative_to(source_dir),'Local adapter include escapes source directory'
        data=path.read_bytes();result[name]=data
        for local in re.findall(rb'^\s*#include\s*"([^"\n]+)"',data,re.M):
            rel=local.decode()
            included=(path.parent/rel).resolve()
            if included.is_file() and included.is_relative_to(source_dir):
                pending.append(str(included.relative_to(source_dir)))
    assert {'dpdkrf_oai.c','dpdkrf_oai.h','dpdkrf_if.h','dpdkrf_timestamp.h'} <= result.keys()
    assert not any(Path(x).name in ['common_lib.h','nr-softmodem.h'] for x in result)
    return result

def abi_commands(compile_cmd,out):
    # Compile-only metadata object, with exactly the adapter's reference headers.
    c=[];i=0
    while i<len(compile_cmd):
        arg=compile_cmd[i]
        if arg in ['-o','-MT','-MF','-c']:i+=2;continue
        if arg in ['-MD','-MMD']:i+=1;continue
        c.append(arg);i+=1
    c+=['-O0','-S','-o',str(out/'abi-proof.s'),'-c',str(out/'abi-proof.c')]
    fields=['openair0_cfg','priv','trx_start_func','trx_end_func','trx_read_func',
            'trx_write_func','trx_set_freq_func','trx_set_gains_func','trx_stop_func','reOrder']
    expr={'device_size':'sizeof(openair0_device_t)','config_size':'sizeof(openair0_config_t)',
          'device_enum':'DPDKRF_DEV'}
    expr.update({f:'offsetof(openair0_device_t,'+f+')' for f in fields})
    source='#include "common_lib.h"\n#include <stddef.h>\n'+''.join(
        'const unsigned long long rf_abi_'+name+' = '+value+';\n' for name,value in expr.items())
    return c,source,list(expr)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('role',choices=['gnb','ue'])
    p.add_argument('--current-source-dir',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--execute',action='store_true')
    a=p.parse_args()
    assert Path('/proc').is_dir() and ROOT.is_dir(),'Run this plan/build helper on own gNB only'
    repo=ROOT/('reference-'+a.role);build=repo/'build-reference'
    source_dir=a.current_source_dir.resolve();out=a.output.resolve()
    assert out.is_relative_to(ROOT/'reference-current-io') and out!=ROOT/'reference-current-io'
    assert not out.exists(),'Use a fresh output directory; never overwrite an overlay'
    source=source_snapshot(source_dir)
    data=source['dpdkrf_oai.c']
    for token in [b'dpdkrf_rx_timestamp',b'dpdkrf_tx_timestamp']:
        assert token in data,'Current I/O epoch path missing'
    if a.role=='ue':
        for token in [b'DPDKRF_RX_SHIFT',b'DPDKRF_RX_AFTER_TUNE_SHIFT',b'rx_frequency_tuned']:
            assert token in data,'Current UE acquisition/post-tune scale missing'
    before=protected_files(repo,build)
    commands=subprocess.check_output(['ninja','-C',str(build),'-t','commands','oai_dpdkrfdevif'],text=True)
    compile_cmd,link_cmd=parse_commands(commands,repo,build,out)
    abi_cmd,abi_src,abi_names=abi_commands(compile_cmd,out)
    plan={'role':a.role,'status':'plan_only','source_dir':str(source_dir),'reference_tree':str(repo),
          'output':str(out),'compile_command':compile_cmd,'link_command':link_cmd,'abi_command':abi_cmd,
          'current_source_hashes':{k:hashlib.sha256(v).hexdigest() for k,v in source.items()},
          'protected_reference_hashes':before,'abi_reference_header_sha256':digest(repo/'radio/COMMON/common_lib.h'),
          'runtime_requirement':'Use reference executable and reference PHY/helper library directory; adapter loader points only to this loader dir; LD_LIBRARY_PATH has deps-haswell, current rebuilt role-driver before fallback deps. Verify /proc/PID/maps.',
          'no_reference_source_or_binary_overwrite':True}
    if not a.execute:
        print(json.dumps(plan,indent=2));return
    for task in Path('/proc').glob('[0-9]*'):
        try:
            assert (task/'exe').resolve().name not in ['nr-softmodem','nr-uesoftmodem'],'RF must be stopped before compile'
        except (FileNotFoundError,PermissionError):pass
    out.mkdir(parents=True,exist_ok=False);(out/'source').mkdir();(out/'loader').mkdir()
    for name,value in source.items():
        dest=out/'source'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(value)
    (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    (out/'abi-proof.c').write_text(abi_src)
    env=dict(os.environ,CCACHE_DISABLE='1')
    try:
        for label,cmd in [('compile',compile_cmd),('link',link_cmd),('abi',abi_cmd)]:
            result=subprocess.run(cmd,cwd=build,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120)
            (out/(label+'.stdout')).write_text(result.stdout);(out/(label+'.stderr')).write_text(result.stderr)
            assert result.returncode==0,label+' failed; see isolated logs'
        loader=out/'loader';lib=loader/'liboai_dpdkrfdevif.so'
        (loader/'liboai_device.so').symlink_to(lib.name)
        binary=lib.read_bytes()
        required=['DPDKRF hardware timestamp regressed','DPDKRF TX before RX epoch']
        if a.role=='ue':required+=['DPDKRF_RX_SHIFT','DPDKRF_RX_AFTER_TUNE_SHIFT']
        assert all(s.encode() in binary for s in required)
        asm=(out/'abi-proof.s').read_text();values={}
        for name in abi_names:
            match=re.search(r'^rf_abi_'+name+r':\s*\n\s*\.quad\s+(\d+)',asm,re.M)
            assert match,('Missing ABI constant',name)
            values[name]=int(match[1])
        dynamic=subprocess.check_output(['readelf','-d',str(lib)],text=True)
        assert 'Library runpath: [$ORIGIN]' in dynamic
        assert 'Shared library: [libdpdkrf.so]' in dynamic
        dependencies=(out/'adapter.d').read_text()
        assert str(repo/'radio/COMMON/common_lib.h') in dependencies,'Reference COMMON header not actually consumed'
        assert str(ROOT/'ran/radio/COMMON') not in dependencies,'Own COMMON ABI leaked into reference adapter'
        exports=subprocess.check_output(['nm','-D','--defined-only',str(lib)],text=True)
        export_names={line.split()[-1] for line in exports.splitlines() if line.split()}
        assert {'device_init','test_dpdkrf_read','test_dpdkrf_write'} <= export_names
        plan.update(status='built_not_deployed',output_sha256=digest(lib),abi_values=values,
                    actual_reference_common_header_in_dependency_file=True,
                    entry_points_present=['device_init','test_dpdkrf_read','test_dpdkrf_write'],
                    dynamic=[l.strip() for l in dynamic.splitlines() if any(t in l for t in ['NEEDED','RUNPATH'])])
    finally:
        after=protected_files(repo,build)
        plan['protected_reference_hashes_unchanged']=(before==after)
        plan['source_inputs_unchanged']=all((source_dir/k).read_bytes()==v for k,v in source.items())
        (out/'result.json').write_text(json.dumps(plan,indent=2)+'\n')
        assert before==after,'Protected reference artifacts changed; do not use overlay'
        assert plan['source_inputs_unchanged'],'Source inputs changed during build; do not use overlay'
    print(json.dumps({'status':plan['status'],'output':str(out),'sha256':plan['output_sha256'],
                      'reference_unchanged':True,'abi':plan['abi_values']},indent=2))

if __name__=='__main__':main()
