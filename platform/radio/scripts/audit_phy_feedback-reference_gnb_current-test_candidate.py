"""Offline positive/negative gates; never imports an RF-running entry point."""
from pathlib import Path, PurePosixPath
import copy
import hashlib
import importlib.util
import json
import subprocess
import sys
import ast
import argparse
import re
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1]
ACTUAL_ROOT = '--actual-root' in sys.argv
TARGET = WORK if ACTUAL_ROOT else HERE
spec = importlib.util.spec_from_file_location('gate', TARGET / 'reference_gnb_live.py')
gate = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate)
registry = json.loads((TARGET / 'reference_gnb_registry.json').read_text())
root = PurePosixPath(registry['root']); case = 'offline_reference161'; work = root / 'private' / case
manifest = {'role': 'gnb', 'command': ['taskset', '-c', '8-15', str(root / gate.EXE), '-O', str(work / 'run.conf'),
    '--thread-pool', '14,15', '--loader.oai_device.shlibpath', str(root / gate.LOADER)],
    'experiment_options': {'reference_current_io': True, 'dl_max_mcs': None},
    'reference_source_manifest': {'source_head': registry['source_head'], 'source_patch_sha256': registry['source_patch_sha256']},
    'files': {str(root / rel): value for rel, value in registry['files'].items()}}
baseline = json.loads((WORK / 'private_snapshots/recent/software156/gnb/manifest.json').read_text())
env = copy.deepcopy(baseline['env'])
for key in ('OAI_HARQ_LINK_DIAG', 'OAI_HARQ_LINK_STRIDE', 'OAI_MAC_RATE_DIAG'):
    env.pop(key, None)
env['LD_LIBRARY_PATH'] = ':'.join(str(root / item) for item in
    ('reference-gnb/build-reference', 'deps-haswell/lib', 'driver-source/OAI_IF', 'deps/lib'))
env['DPDKRF_REFERENCE_SINGLE_QOS'] = '1'
maps = {k: {'sha256': v, 'mapping_matches_disk': True} for k, v in registry['absolute_files'].items()}
results = []


def test(name, fn, accepted=True):
    try:
        fn(); actual = True; error = None
    except (AssertionError, RuntimeError, KeyError) as e:
        actual = False; error = str(e)
    assert actual == accepted, (name, actual, error)
    results.append({'name': name, 'passed': True, 'accepted': actual, 'expected_rejection': error})


def manifest_edit(fn):
    value = copy.deepcopy(manifest); fn(value)
    gate.validate_manifest(value, root, case, registry)


test('accept exact registered reference manifest', lambda: gate.validate_manifest(manifest, root, case, registry))
for key, value in [('role', 'ue'), ('reference_source_manifest', {}), ('files', {})]:
    test('reject manifest ' + key, lambda k=key,v=value: manifest_edit(lambda d: d.update({k:v})), False)
for key, value in [('reference_current_io',False), ('dl_max_mcs',19), ('gnb_tpool_split',True),
                   ('ue_pipeline_variant','pipeline5'), ('mlx5_no_cqe_comp',True), ('mlx5_safe',True)]:
    test('reject experiment ' + key, lambda k=key,v=value: manifest_edit(lambda d: d['experiment_options'].update({k:v})), False)
for index, value in [(2,'0-31'), (3,str(root/'ran/build-dpdkrf/nr-softmodem')),
                     (5,str(work/'other.conf')), (7,'14,3'), (9,str(root/'reference-gnb/build-reference'))]:
    test('reject argv index ' + str(index), lambda i=index,v=value: manifest_edit(lambda d:d['command'].__setitem__(i,v)),False)
test('reject continuous TX appended', lambda: manifest_edit(lambda d:d['command'].append('--continuous-tx')),False)


def env_edit(key, value):
    changed = dict(env); changed[key] = value; gate.validate_environment(changed, root)


test('accept registered active environment', lambda: gate.validate_environment(env, root))
for key, value in [('LD_LIBRARY_PATH',str(root/'deps/lib')), ('DPDKRF_REFERENCE_SINGLE_QOS','0'),
                   ('DPDKRF_GNB_SISO_COPY_MODE','rx'), ('DPDKRF_PACKET_LEAD','256'),
                   ('DPDKRF_EAL_ARGS',env['DPDKRF_EAL_ARGS'].replace('256','512')),
                   ('LD_PRELOAD','/tmp/alternate.so'), ('OAI_HARQ_LINK_DIAG','1'),
                   ('OAI_MAC_RATE_DIAG','1'), ('DPDKRF_GNB_REUSE_RX_MBUF','1'), ('DPDKRF_GNB_TX_ZERO_CACHE','1')]:
    test('reject environment ' + key, lambda k=key,v=value: env_edit(k,v),False)


def maps_edit(fn):
    changed = copy.deepcopy(maps); fn(changed); gate.validate_map_records(changed, registry)


test('accept exact mappings with inode binding', lambda: gate.validate_map_records(maps, registry))
for path in registry['required_maps']:
    test('reject missing ' + Path(path).name, lambda p=path: maps_edit(lambda d:d.pop(p)),False)
    test('reject changed hash ' + Path(path).name, lambda p=path: maps_edit(lambda d:d[p].update(sha256='0'*64)),False)
    test('reject replaced inode ' + Path(path).name, lambda p=path: maps_edit(lambda d:d[p].update(mapping_matches_disk=False)),False)
for path in [str(root/'ran/build-dpdkrf/libldpc.so'), str(root/'reference-gnb/build-reference/liboai_dpdkrfdevif.so'),
             str(root/'deps/lib/librte_eal.so.21.0'), '/usr/lib/libdpdkrf.so', str(root/gate.LOWER)+' (deleted)']:
    test('reject wrong/deleted mapping ' + path, lambda p=path: maps_edit(lambda d:d.update({p:{'sha256':'0'*64,'mapping_matches_disk':True}})),False)
dep = next(k for k in maps if '/deps-haswell/' in k)
test('reject modified Haswell dependency', lambda: maps_edit(lambda d:d[dep].update(sha256='0'*64)),False)
test('registration digest matches embedded constant', lambda: gate.require(
    hashlib.sha256((TARGET/'reference_gnb_registry.json').read_bytes()).hexdigest()==gate.REGISTRY_SHA256,'registry mismatch'))


def wrapper(args, changed=True):
    if ACTUAL_ROOT:
        path = WORK/'run_link_trial.py' if changed else HERE/'preview/run_link_trial.py'
    else:
        path = HERE/'preview/run_link_trial.py' if changed else WORK/'run_link_trial.py'
    result = subprocess.run([sys.executable,str(path),'offline161','--dry-run',*args],capture_output=True,text=True)
    return result.returncode, result.stdout, result.stderr


own0 = wrapper([],False); own1 = wrapper([])
assert own0[0] == own1[0] == 0 and json.loads(own0[1]) == json.loads(own1[1])
results.append({'name':'existing wrapper default arguments byte-equivalent JSON','passed':True})
valid = ['--gnb-reference','--no-mcs-ceiling','--no-harq-trace']
code, out, err = wrapper(valid); assert code == 0,err
args = json.loads(out)['arguments']
assert all(x in args for x in ['--gnb-reference','--reference-current-io','--ue-control-reliable','--ue-worker-profile','e6','--ue-aligned-tx-layout'])
assert not any(x in args for x in ['--dl-max-mcs','--harq-link-diag','--mac-rate-diag','--ue-reference','--cont-fo-comp'])
results.append({'name':'reference wrapper forwards only compatible owned UE e6 profile','passed':True})
code, out, err = wrapper(['--no-mcs-ceiling','--no-harq-trace','--no-mac-rate-diag']); assert code == 0,err
assert '--mac-rate-diag' not in json.loads(out)['arguments']
results.append({'name':'own control can explicitly disable matching diagnostics','passed':True})
for extra in [[],['--no-mcs-ceiling'],['--no-harq-trace']]:
    assert wrapper(['--gnb-reference',*extra])[0] != 0
    results.append({'name':'reference requires explicit exclusions '+str(extra),'passed':True})
for extra in [['--reference-reliable-v2'],['--software-fo','--fixed-rx-shift','1'],['--gnb-reuse-rx-mbuf'],
              ['--gnb-poll-rr'],['--pdcp-reordering-ms','200']]:
    assert wrapper(valid+extra)[0] != 0
    results.append({'name':'reference rejects '+str(extra),'passed':True})
if ACTUAL_ROOT:
    assert wrapper(valid+['--gnb-tx-zero-cache'])[0] != 0
    results.append({'name':'actual reference rejects new zero-cache option','passed':True})
    code,out,err=wrapper(['--gnb-tx-zero-cache']); assert code==0,err
    assert '--gnb-tx-zero-cache' in json.loads(out)['arguments']
    results.append({'name':'actual owned wrapper retains new zero-cache option','passed':True})
    assert wrapper(['--gnb-tx-zero-cache','--gnb-reuse-rx-mbuf'])[0] != 0
    results.append({'name':'actual owned wrapper rejects combined lower candidates','passed':True})
    assert b'\r\n' not in (WORK/'reference_gnb_registry.json').read_bytes()
    results.append({'name':'actual root registry retains exact LF bytes','passed':True})
    for path in ['owned_thread_snapshot.py','audit_timing/gtp_socket_snapshot.py','run_controlled_case.py']:
        approved=ast.dump(ast.parse((HERE/'preview'/Path(path).name).read_text(encoding='utf-8')),include_attributes=False)
        actual=ast.dump(ast.parse((WORK/path).read_text(encoding='utf-8')),include_attributes=False)
        assert actual==approved,path
        results.append({'name':'actual '+path+' AST equals approved candidate','passed':True})
    def parse_only(script,args):
        source=(WORK/script).read_text(encoding='utf-8')
        begin=source.index('p=argparse.ArgumentParser()')
        end=source.index("if a.action=='status':",begin) if script=='platform_control.py' else source.index('os.umask(0o077)',begin)
        # Execute exactly argument declarations and pre-launch guards, never the
        # earlier imports/functions or the later action/RF/filesystem sections.
        code=compile(source[begin:end],script+'[parser-and-guards-only]','exec')
        previous=sys.argv
        try:
            sys.argv=[script,*args]
            ns={'argparse':argparse,'re':re,'os':SimpleNamespace(geteuid=lambda:0)}
            exec(code,ns)
            return ns['a']
        finally:
            sys.argv=previous
    pbase=['start','offline161','--driver','rebuilt','--dpdk-haswell','--siso-copy-mode','both',
           '--ue-control-reliable','--ue-wide-cpus','--ue-worker-profile','e6','--ue-aligned-tx-layout',
           '--gnb-reference','--reference-current-io']
    gbase=['gnb','offline161','--driver','rebuilt','--dpdk-haswell','--siso-copy-mode','both',
           '--gnb-reference','--reference-current-io']
    for script,base in [('platform_control.py',pbase),('radio_session.py',gbase)]:
        test('actual '+script+' accepts matched reference guards',lambda s=script,b=base:parse_only(s,b))
        for extra in [['--gnb-tx-zero-cache'],['--dl-max-mcs','19'],['--harq-link-diag'],['--gnb-reuse-rx-mbuf'],['--gnb-tpool-split']]:
            test('actual '+script+' rejects reference '+str(extra),lambda s=script,b=base,x=extra:parse_only(s,b+x),False)
        owned=[x for x in base if x not in ('--gnb-reference','--reference-current-io')]
        test('actual '+script+' retains owned zero-cache',lambda s=script,b=owned:parse_only(s,b+['--gnb-tx-zero-cache']))
        test('actual '+script+' rejects combined lower modes',lambda s=script,b=owned:parse_only(s,b+['--gnb-tx-zero-cache','--gnb-reuse-rx-mbuf']),False)
status = {'status':'all_offline_tests_passed','count':len(results),'tests':results,
          'limitations':['No live /proc, pidfd socket or RF operation was executed; live process-generation and OS ownership checks still require the controlled parent run.',
                         'Source patch hash is registered; its complete remote content was not available in this local audit.'],
          'actual_root':ACTUAL_ROOT,
          'candidate_gate_sha256':hashlib.sha256((TARGET/'reference_gnb_live.py').read_bytes()).hexdigest()}
if ACTUAL_ROOT:
    paths=['reference_gnb_live.py','reference_gnb_registry.json','run_link_trial.py','run_controlled_case.py',
           'owned_thread_snapshot.py','audit_timing/gtp_socket_snapshot.py','platform_control.py','radio_session.py']
    status['actual_root_source_hashes']={p:hashlib.sha256((WORK/p).read_bytes()).hexdigest() for p in paths}
(HERE/('actual-root-test-results.json' if ACTUAL_ROOT else 'test-results.json')).write_text(json.dumps(status,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:status[k] for k in ('status','count','candidate_gate_sha256')}))
