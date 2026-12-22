"""Guarded UL-outcome installation, default inspect. No build or RF. Rollback bindings first, then main/source."""
from pathlib import Path
import argparse, hashlib, json, os, shutil, stat, time
R=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
A=Path(__file__).resolve().parent
OP=R/'private/gnb-ul-outcome-20261116T082042'
OLD_STAGE=R/'candidates/rlc-poll-highest-v2-initial'
NEW_STAGE=R/'candidates/rlc-poll-highest-v2-ul-outcome01'
OLD_MAIN='8caa7fc67ffd2a29686c7ceced9878a3efc619877ce6a581fa259f87ad9c57a8'
NEW_MAIN='c797f8bf48e1a108627fc765f1d39b7e58df73d1cac9074d77a1a521598efb43'
SOURCE_OLD='b5d5e3012972237dcd7a12dbc2c3cc20d4b2f9965079f0a5bfadabb98e2651ee'
SOURCE_NEW='739241b22083cdb4bd2e03d2d5dbc5b2a44b5edaf7504570042cff4eea7ab44a'
HEADER_NEW='be05797d798c9113fe417e8a98a122ae640db7659965b6ddbd52bd509204a949'
HELPER_OLD='39f0ca2dec1a6068a9a0af6db76a4f869688c0e8596437cc4531f14f891c74cf'
HELPER_NEW='3dacb228836b4706d29b49b736d22682367178e18bfa9813d15770f9c5bd4967'
RLC_SOURCE='c7e79155c61ef553df607765331eea2de2ba0dc13ea71732838fcef20a82e8e4'
OLD_STAGE_SHA='c4358c8e76aa079b5e12b3d2d4d01546335da08f0877439a697233f8d083beae'
BUILT_SHA='f3a70633948e92a118a9667fb82fc294c0deedec573a9466100fed395a363390'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,v):
    tmp=p.with_name(p.name+'.tmp');assert not tmp.exists();tmp.write_text(json.dumps(v,indent=2)+'\n');os.replace(tmp,p)
def paths():
    base=R/'ran/openair2/LAYER2/NR_MAC_gNB'
    return {'main':R/'ran/build-dpdkrf/nr-softmodem','source':base/'gNB_scheduler_ulsch.c',
            'header':base/'oai_ul_outcome_diag.h','helper':R/'scripts/verify_gnb_rx_burst.py','stage':NEW_STAGE/'state.json'}
def snapshot(p):
    assert not p.is_symlink(),('symlink',str(p))
    if not p.exists():return None
    assert p.is_file();s=p.stat()
    return {'sha256':sha(p),'size':s.st_size,'mode':stat.S_IMODE(s.st_mode),'uid':s.st_uid,'gid':s.st_gid,'mtime_ns':s.st_mtime_ns}
def no_rf():
    for p in Path('/proc').glob('[0-9]*'):
        try:
            comm=(p/'comm').read_text().strip()
            assert comm not in ('nr-softmodem','nr-uesoftmodem','lte-softmodem','lte-uesoftmodem'),('radio_active',p.name)
            if comm.startswith('python'):
                assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (p/'cmdline').read_bytes().split(b'\0') if x),('radio_supervisor',p.name)
            if comm in ('cc1','cc1plus','ld','collect2','ninja','make','cmake'):
                cwd=(p/'cwd').resolve();assert cwd!=R/'ran/build-dpdkrf' and R/'ran/build-dpdkrf' not in cwd.parents,('concurrent_build',p.name)
        except (FileNotFoundError,ProcessLookupError):pass
def atomic(src,dst,meta):
    assert not dst.is_symlink() and dst.resolve().is_relative_to(R)
    tmp=dst.with_name(dst.name+'.uldiag-'+str(os.getpid()));assert not tmp.exists()
    try:
        shutil.copyfile(src,tmp);os.chown(tmp,meta['uid'],meta['gid']);os.chmod(tmp,meta['mode'])
        os.utime(tmp,ns=(meta['mtime_ns'],meta['mtime_ns']));os.replace(tmp,dst)
    finally:
        if tmp.exists():tmp.unlink()
def protected(manifest):
    ps=paths();out={}
    for name,old in manifest['protected'].items():
        if name in (str(ps['main']),str(ps['source'])):continue
        p=Path(name);s=p.stat()
        assert sha(p)==old['sha256'] and s.st_size==old['size'] and s.st_mtime_ns==old['mtime_ns'],('protected',name)
        assert s.st_mode==old['mode'] and s.st_uid==old['uid'] and s.st_gid==old['gid'],('metadata',name)
        out[name]=old['sha256']
    assert sha(OLD_STAGE/'state.json')==OLD_STAGE_SHA
    assert sha(R/'ran/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c')==RLC_SOURCE
    return out
def inspect():
    no_rf();ps=paths();assert sha(OP/'built-manifest.json')==BUILT_SHA
    manifest=json.loads((OP/'built-manifest.json').read_text())
    assert manifest['status']=='isolated_built_not_installed' and manifest['protected_unchanged'] is True
    assert manifest['baseline_link_sha256']==OLD_MAIN and manifest['main_sha256']==NEW_MAIN
    assert manifest['changed_archive_members']==['gNB_scheduler_ulsch.c.o'] and manifest['unchanged_archive_members']==64
    source={'main':OP/'stage/nr-softmodem','source':OP/'stage/gNB_scheduler_ulsch.c','header':OP/'stage/oai_ul_outcome_diag.h','helper':A/'verify_gnb_rx_burst.py'}
    expected={'main':NEW_MAIN,'source':SOURCE_NEW,'header':HEADER_NEW,'helper':HELPER_NEW}
    for k,h in expected.items():assert sha(source[k])==h,('candidate',k)
    assert sha(ps['main'])==OLD_MAIN and sha(ps['source'])==SOURCE_OLD and sha(ps['helper'])==HELPER_OLD
    assert not ps['header'].exists() and not NEW_STAGE.exists()
    assert not (OP/'install-receipt.json').exists(),'Already attempted; use recorded receipt, not blind reinstall'
    protected(manifest)
    oldstate=json.loads((OLD_STAGE/'state.json').read_text());assert oldstate['phase']=='complete' and oldstate['main_sha256']==OLD_MAIN and oldstate['source_sha256']==RLC_SOURCE
    return manifest,source,expected
def restore(receipt):
    no_rf();ps=paths();assert sha(OP/'built-manifest.json')==BUILT_SHA
    manifest=json.loads((OP/'built-manifest.json').read_text());protected(manifest)
    if NEW_STAGE.exists():assert not NEW_STAGE.is_symlink() and set(x.name for x in NEW_STAGE.iterdir())<={'state.json'},'Foreign new-stage files'
    # Validate all current states and all backups before the first restoration.
    for k,dst in ps.items():
        current=snapshot(dst);before=receipt['before'][k];expected=receipt['after'].get(k)
        assert current==before or (expected is not None and current==expected),('foreign_change',k)
        if before is not None:assert sha(OP/'before-install'/k)==before['sha256'],('backup_corrupt',k)
    for k in ('stage','helper','main','header','source'):
        dst=ps[k];before=receipt['before'][k]
        if snapshot(dst)==before:continue
        if before is None:dst.unlink()
        else:atomic(OP/'before-install'/k,dst,before)
    if NEW_STAGE.exists():
        assert not list(NEW_STAGE.iterdir()),'Foreign new-stage files';NEW_STAGE.rmdir()
    for k,p in ps.items():assert snapshot(p)==receipt['before'][k],('restore_mismatch',k)
    protected(manifest);receipt['status']='rolled_back_exact';receipt['rollback_order']=['stage','helper','main','header','source'];save(OP/'install-receipt.json',receipt)
def install():
    manifest,sources,expected=inspect();ps=paths();before={k:snapshot(p) for k,p in ps.items()}
    receipt={'schema':1,'status':'backing_up','operation':str(OP),'before':before,'after':{},'production_RF_started':False,'main_before':OLD_MAIN,'main_after':NEW_MAIN,'new_rlc_stage':str(NEW_STAGE),'old_stage_unchanged_sha256':OLD_STAGE_SHA}
    backup=OP/'before-install';backup.mkdir()
    for k,meta in before.items():
        if meta:shutil.copy2(ps[k],backup/k);assert sha(backup/k)==meta['sha256']
    save(OP/'install-receipt.json',receipt)
    try:
        no_rf()
        for k in ('source','header','main','helper'):
            meta=before[k] or {**before['source'],'mode':0o644}
            newmeta={**meta,'mtime_ns':sources[k].stat().st_mtime_ns}
            # Persist the precise permitted new state before replacement for exception recovery.
            receipt['after'][k]={**newmeta,'sha256':expected[k],'size':sources[k].stat().st_size};save(OP/'install-receipt.json',receipt)
            assert snapshot(ps[k])==before[k],('foreign_change_before_replace',k)
            atomic(sources[k],ps[k],newmeta);assert snapshot(ps[k])==receipt['after'][k]
        NEW_STAGE.mkdir()
        stage={'phase':'complete','stage':str(NEW_STAGE),'source_sha256':RLC_SOURCE,'main_sha256':NEW_MAIN,'current':{str(ps['main']):snapshot(ps['main'])},'parent_stage':str(OLD_STAGE),'parent_stage_sha256':OLD_STAGE_SHA,'diagnostic_build_receipt':str(OP/'built-manifest.json'),'diagnostic_default':'OFF','rf_restart_forbidden':False,'scope':'Original RLC unchanged; isolated UL outcome metadata-only candidate'}
        sf=OP/'new-rlc-stage.json';save(sf,stage)
        meta={**before['source'],'mode':0o600,'mtime_ns':sf.stat().st_mtime_ns}
        receipt['after']['stage']={**meta,'sha256':sha(sf),'size':sf.stat().st_size};save(OP/'install-receipt.json',receipt)
        atomic(sf,ps['stage'],meta)
        for k,p in ps.items():assert snapshot(p)==receipt['after'][k]
        protected(manifest);receipt['status']='installed_default_off_RF_off';save(OP/'install-receipt.json',receipt)
    except BaseException:
        restore(receipt);raise
    return receipt
def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');p.add_argument('--rollback',action='store_true');a=p.parse_args()
    if a.rollback:
        receipt=json.loads((OP/'install-receipt.json').read_text())
        if a.execute:restore(receipt)
        print(json.dumps({'status':receipt['status'] if a.execute else 'rollback_plan','operation':str(OP),'RF_started':False}));return
    if a.execute:r=install();print(json.dumps({'status':r['status'],'main_sha256':NEW_MAIN,'stage':str(NEW_STAGE),'operation':str(OP)}))
    else:inspect();print(json.dumps({'status':'inspect_passed_RF_off','main_after':NEW_MAIN,'stage':str(NEW_STAGE)}))
if __name__=='__main__':main()
