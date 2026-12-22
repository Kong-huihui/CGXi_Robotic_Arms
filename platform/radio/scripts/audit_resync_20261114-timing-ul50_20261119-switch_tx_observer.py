"""UE-only RF-idle install/restore of the isolated counter-only adapter."""
from pathlib import Path
import argparse,hashlib,json,os,shutil,time
R=Path('/home/kong/fix_oran/hardware_migration_20261113')
A=R/'private/ue-tx-observer-20261119';S=A/'stage'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def idle():
    for p in Path('/proc').glob('[0-9]*'):
        try:
            assert (p/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem'),'RF active'
            assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (p/'cmdline').read_bytes().split(b'\0') if x),'Supervisor active'
        except (FileNotFoundError,ProcessLookupError):pass
def main(action):
    idle();build=json.loads((A/'build-result.json').read_text());assert build['production_unchanged']
    paths={R/'ran/build-dpdkrf/liboai_dpdkrfdevif.so':S/'liboai_dpdkrfdevif.so',R/'ran/radio/DPDKRF/dpdkrf_oai.c':S/'dpdkrf_oai.c',R/'ran/radio/DPDKRF/ue_tx_observer.h':S/'ue_tx_observer.h'}
    expected=[build['adapter_sha256'],build['source_sha256'],build['header_sha256']]
    assert all(sha(p)==h for p,h in zip(paths.values(),expected))
    before=A/'installed-before';state=A/'switch-state.json'
    if action=='install':
        if state.exists():
            previous=json.loads(state.read_text());records=previous['before']
            assert set(records)=={str(p) for p in paths},'Saved transaction paths differ'
            assert all(not x['existed'] or sha(before/Path(p).name)==x['sha256'] for p,x in records.items()),'Saved original changed'
            if previous['phase']=='installed_RF_off':
                assert all(sha(p)==h for p,h in zip(paths,expected)),'Installed files changed'
                assert sha(R/'ran/build-dpdkrf/nr-uesoftmodem')==build['protected'][str(R/'ran/build-dpdkrf/nr-uesoftmodem')]
                print(json.dumps({'phase':'installed_RF_off','already_installed':True,'main_unchanged':True}));return
            assert previous['phase']=='restored_RF_off','Incomplete transaction requires inspection'
            assert all((sha(Path(p))==x['sha256']) if x['existed'] else not Path(p).exists() for p,x in records.items()),'Restored files changed'
        else:
            assert not before.exists(),'Orphaned original backup requires inspection'
            # Validate every destination before creating the immutable original backup.
            for dst in paths:
                if dst.name!='ue_tx_observer.h':assert sha(dst)==build['protected'][str(dst)]
                else:assert not dst.exists(),'Unowned header already exists'
            before.mkdir();records={}
            for dst,src in paths.items():
                existed=dst.exists()
                st=dst.stat() if existed else (R/'ran/radio/DPDKRF/dpdkrf_oai.c').stat()
                if existed:shutil.copy2(dst,before/dst.name)
                records[str(dst)]={'existed':existed,'sha256':sha(dst) if existed else None,'mode':st.st_mode&0o777,'uid':st.st_uid,'gid':st.st_gid}
        state.write_text(json.dumps({'phase':'prepared','before':records},indent=2)+'\n')
        for dst,src in paths.items():
            old=records[str(dst)];tmp=dst.with_name(dst.name+'.rxscale-new');assert not tmp.exists()
            shutil.copyfile(src,tmp);os.chmod(tmp,old['mode']);os.chown(tmp,old['uid'],old['gid']);os.replace(tmp,dst)
        assert all(sha(p)==h for p,h in zip(paths,expected))
        state.write_text(json.dumps({'phase':'installed_RF_off','before':records,'candidate_adapter':build['adapter_sha256'],'unix':time.time()},indent=2)+'\n')
    else:
        v=json.loads(state.read_text());assert v['phase']=='installed_RF_off'
        assert all(sha(p)==h for p,h in zip(paths,expected))
        for dst in paths:
            old=v['before'][str(dst)]
            if old['existed']:
                saved=before/dst.name;assert sha(saved)==old['sha256']
                tmp=dst.with_name(dst.name+'.rxscale-restore');assert not tmp.exists()
                shutil.copy2(saved,tmp);os.chmod(tmp,old['mode']);os.chown(tmp,old['uid'],old['gid']);os.replace(tmp,dst)
            else:dst.unlink()
        assert all((sha(Path(p))==x['sha256']) if x['existed'] else not Path(p).exists() for p,x in v['before'].items())
        v.update(phase='restored_RF_off',unix=time.time());state.write_text(json.dumps(v,indent=2)+'\n')
    print(json.dumps({'phase':json.loads(state.read_text())['phase'],'main_unchanged':sha(R/'ran/build-dpdkrf/nr-uesoftmodem')==build['protected'][str(R/'ran/build-dpdkrf/nr-uesoftmodem')]}))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=('install','restore'));main(p.parse_args().action)
