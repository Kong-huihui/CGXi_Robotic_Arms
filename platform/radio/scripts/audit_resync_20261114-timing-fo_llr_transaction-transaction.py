"""RF-off, receipt-sealed FO+LLR install and binding transaction. No SSH/build/RF.

Default action is inspect. Mutations require --execute and a caller-supplied
plan SHA. Rollback order is rollback-bindings, then rollback-main. The temporary
main/binding mismatch deliberately cannot pass any launch gate.
"""
from pathlib import Path
import argparse, hashlib, json, os, shutil, time

ROOT = Path('/home/kong/fix_oran/hardware_migration_20261113')
FO_MAIN = 'f249c835981052c4b947b0bee14e8b9fdd78633381222eb30dd619102c62bf38'
MAIN = 'ran/build-dpdkrf/nr-uesoftmodem'
SOURCE = 'ran/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'
HEADER = 'ran/common/utils/nr/nr_private_llr_capture.h'
SOURCE_OLD = '6f157fc0d39157f0b78a14762b20d6ceab07eafba5ddc9d7db087f721267ee00'
SOURCE_NEW = '4da3d0604e82c53ea1e14552642f9fd810f1e66b69d69f37935eb8388bab4e50'
HEADER_NEW = '3f38666947b2e8bec277423ebc5c644cf94efdbbc823dc1c108d28b13c763ab3'
OLD_BINDINGS = ('configs/ue-sync-iq-gain2-registry.json',
                'configs/ue-prach-linear-amp-registry.json',
                'configs/ue-fo-phase-continuous-registry.json',
                'scripts/ue_prach_linear_amp.py', 'scripts/ue_fo_phase_continuous.py')
NEW_BINDINGS = ('configs/private-llr-registry.json', 'scripts/private_llr_runtime.py')

def need(ok, why):
    if not ok: raise ValueError(why)

def digest(raw): return hashlib.sha256(raw).hexdigest()
def sha(path): return digest(Path(path).read_bytes())
def encoded(value): return (json.dumps(value, indent=2)+'\n').encode()

def plain(path):
    need(path.resolve()==path and not path.is_symlink(), 'Unsafe path '+str(path))

def metadata(path):
    plain(path); s=path.stat()
    return dict(sha256=sha(path), size=s.st_size, mode=s.st_mode&0o777,
                uid=s.st_uid, gid=s.st_gid, mtime_ns=s.st_mtime_ns, atime_ns=s.st_atime_ns)

def stable(meta): return {k:v for k,v in meta.items() if k!='atime_ns'}

def idle(root):
    for p in Path('/proc').glob('[0-9]*'):
        try:
            comm=(p/'comm').read_text().strip()
            need(comm not in ('nr-softmodem','nr-uesoftmodem','lte-softmodem','lte-uesoftmodem'), 'Active radio '+p.name)
            args=(p/'cmdline').read_bytes().split(b'\0')
            need(not any(Path(a.decode(errors='replace')).name=='radio_session.py' for a in args if a), 'Active supervisor '+p.name)
            if comm in ('ninja','make','cmake','cc1','cc1plus','ld','lto1'):
                cwd=(p/'cwd').resolve(strict=True)
                need(cwd!=root/'ran' and root/'ran' not in cwd.parents, 'Active owned build '+p.name)
        except (FileNotFoundError, ProcessLookupError): pass

def atomic(path, raw, meta, restore_time=False):
    plain(path); tmp=path.with_name(path.name+'.llr-transaction-new')
    need(not tmp.exists() and not tmp.is_symlink(), 'Temporary path already exists')
    identity=None
    try:
        with tmp.open('xb') as f:
            s=os.fstat(f.fileno()); identity=(s.st_dev,s.st_ino); f.write(raw); f.flush(); os.fsync(f.fileno())
        os.chown(tmp,meta['uid'],meta['gid']); os.chmod(tmp,meta['mode']); os.replace(tmp,path)
        if restore_time: os.utime(path,ns=(meta['atime_ns'],meta['mtime_ns']))
    finally:
        if tmp.exists() and identity:
            s=tmp.stat(); need((s.st_dev,s.st_ino)==identity,'Foreign temporary file'); tmp.unlink()

class Transaction:
    def __init__(self, plan_path, plan_sha):
        self.root=ROOT; self.path=Path(plan_path); plain(self.path)
        need(sha(self.path)==plan_sha,'Unsealed plan'); self.plan_sha=plan_sha
        self.p=json.loads(self.path.read_bytes()); self.op=Path(self.p['operation']); plain(self.op)
        need(self.op.parent==self.root/'private' and self.op.name.startswith('ue-fo-llr-'),'Unexpected operation')
        need(self.path.parent==self.op/'llr-delivery','Plan outside exact delivery directory')
        need(self.p['schema']==1 and self.p['mode']=='receipt-sealed-fo-llr-v1','Plan schema')
        need(self.p['main_before']==FO_MAIN and self.p['candidate_main']!=FO_MAIN,'Wrong baseline/candidate')
        need(set(self.p['main_files'])=={MAIN,SOURCE,HEADER},'Unexpected production changes')
        need(set(self.p['bindings'])==set(OLD_BINDINGS+NEW_BINDINGS),'Unexpected binding targets')
        for key in list(self.p['main_files'])+list(self.p['bindings']):
            need(not Path(key).is_absolute() and '..' not in Path(key).parts,'Unsafe relative path')
        need(self.p['main_files'][MAIN]['before']==FO_MAIN and self.p['main_files'][MAIN]['after']==self.p['candidate_main'],'Main binding')
        need(self.p['main_files'][SOURCE]['before']==SOURCE_OLD and self.p['main_files'][SOURCE]['after']==SOURCE_NEW,'Source binding')
        need(self.p['main_files'][HEADER]['before'] is None and self.p['main_files'][HEADER]['after']==HEADER_NEW,'Header binding')
        self.receipt=self.path.parent/'transaction-receipt.json'; self.backup=self.path.parent/'before'
        self.build_path=self.op/'manifest.json'; plain(self.build_path)
        need(sha(self.build_path)==self.p['build_receipt_sha256'],'Build receipt changed')
        self.b=json.loads(self.build_path.read_bytes())
        need(self.b['status']=='isolated_built_not_installed' and self.b['operation']==str(self.op),'Build status/operation')
        need(self.b['active_main']==FO_MAIN and self.b['baseline_link_sha256']==FO_MAIN,'Build must use installed FO baseline')
        need(self.b['protected_unchanged'] is True and self.b['production_changes'] is False and self.b['RF_started'] is False,'Build did not preserve production')
        need(self.b['candidate_main_sha256']==self.p['candidate_main'] and self.b['changed_archive_members']==['nr_dlsch_decoding.c.o'],'Candidate build mismatch')
        need(self.b['source_before_sha256']==SOURCE_OLD and self.b['source_candidate_sha256']==SOURCE_NEW and self.b['header_sha256']==HEADER_NEW,'Build source mismatch')
        need(self.b['full_ninja_executed'] is False and self.b['default_capture_enabled'] is False,'Unexpected build/capture mode')
        need(len(self.b['archive_members'])==43 and all(v['before']==v['after'] for k,v in self.b['archive_members'].items() if k!='nr_dlsch_decoding.c.o'),'Foreign archive members changed')
        for rel,row in self.p['main_files'].items(): self.asset(row)
        for rel,row in self.p['bindings'].items(): self.asset(row)

    def asset(self,row):
        p=Path(row['asset']); plain(p)
        need(self.op in p.parents and sha(p)==row['after'],'Candidate asset changed '+str(p))
        return p.read_bytes()

    def protected(self):
        for name,old in self.b['protected'].items():
            if Path(name) in (self.root/MAIN,self.root/SOURCE): continue
            now=metadata(Path(name)); need(all(now[k]==v for k,v in old.items() if k!='atime_ns'),'Protected mutation '+name)
        for name,digest_ in self.p['preserved_files'].items():
            plain(Path(name)); need(sha(name)==digest_,'Preserved feature file changed '+name)

    def binding_snapshot(self):
        paths=set((self.root/'configs').glob('*registry*.json'))
        paths|={self.root/x for x in OLD_BINDINGS+NEW_BINDINGS}
        result={}
        for p in sorted(paths):
            plain(p); result[str(p)]=stable(metadata(p)) if p.exists() else None
        return result

    def target_state(self, section, which):
        for rel,row in self.p[section].items():
            path=self.root/rel; plain(path); value=row[which]
            if value is None: need(not path.exists(),'Expected absent target '+rel)
            else: need(path.is_file() and sha(path)==value,'Unexpected target '+rel)

    def save(self,state):
        tmp=self.receipt.with_suffix('.tmp'); need(not tmp.exists(),'Receipt temporary exists')
        with tmp.open('xb') as f: f.write(encoded(state)); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,self.receipt)

    def state(self):
        plain(self.receipt); state=json.loads(self.receipt.read_bytes())
        need(state['plan_sha256']==self.plan_sha and state['operation']==str(self.op),'Foreign transaction receipt')
        return state

    def inspect(self):
        idle(self.root); self.protected(); self.target_state('main_files','before'); self.target_state('bindings','before')
        need(not self.receipt.exists() and not self.backup.exists(),'Already attempted transaction; inspect receipt/rollback')
        return dict(status='RF_off_plan_verified',operation=str(self.op),plan_sha256=self.plan_sha,
                    main_before=FO_MAIN,candidate_main=self.p['candidate_main'],RF_started=False,
                    default_capture_enabled=False,bindings_before=self.binding_snapshot())

    def backup_one(self,rel,meta):
        dest=self.backup/rel; dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(self.root/rel,dest); need(sha(dest)==meta['sha256'],'Backup mismatch')

    def install_main(self):
        state=self.inspect(); self.backup.mkdir(mode=0o700,exist_ok=False)
        state.update(status='main_prepared',metadata_before={})
        for rel,row in self.p['main_files'].items():
            if row['before'] is not None:
                meta=metadata(self.root/rel); state['metadata_before'][rel]=meta; self.backup_one(rel,meta)
        self.save(state)
        try:
            idle(self.root); self.protected(); self.target_state('main_files','before')
            need(self.binding_snapshot()==state['bindings_before'],'Bindings changed before install')
            for rel in (SOURCE,HEADER,MAIN):
                meta=state['metadata_before'][SOURCE if rel==HEADER else rel]
                atomic(self.root/rel,self.asset(self.p['main_files'][rel]),meta)
            self.target_state('main_files','after'); self.protected(); idle(self.root)
            need(self.binding_snapshot()==state['bindings_before'],'Bindings changed during install')
            state.update(status='main_installed_bindings_pending_RF_off',main_installed_unix=time.time()); self.save(state); return state
        except BaseException as e:
            state.update(status='main_failed',error=repr(e)); self.save(state)
            try:self.rollback_main()
            except BaseException as re:state['rollback_error']=repr(re); self.save(state)
            raise

    def register(self):
        state=self.state(); need(state['status']=='main_installed_bindings_pending_RF_off','Main install incomplete')
        idle(self.root); self.protected(); self.target_state('main_files','after'); self.target_state('bindings','before')
        need(self.binding_snapshot()==state['bindings_before'],'Bindings changed since main install')
        for rel in OLD_BINDINGS:
            meta=metadata(self.root/rel); state['metadata_before'][rel]=meta; self.backup_one(rel,meta)
        state['status']='bindings_prepared'; self.save(state)
        try:
            for rel in OLD_BINDINGS+NEW_BINDINGS:
                fallback='configs/ue-sync-iq-gain2-registry.json' if rel.startswith('configs/') else 'scripts/ue_prach_linear_amp.py'
                atomic(self.root/rel,self.asset(self.p['bindings'][rel]),state['metadata_before'].get(rel,state['metadata_before'][fallback]))
            self.target_state('bindings','after'); self.target_state('main_files','after'); self.protected(); idle(self.root)
            self.check_unmodified_bindings(state)
            state.update(status='registered_RF_off_default_capture_OFF',registered_unix=time.time()); self.save(state); return state
        except BaseException as e:
            state.update(status='bindings_failed',error=repr(e)); self.save(state)
            try:self.rollback_bindings()
            except BaseException as re:state['rollback_error']=repr(re); self.save(state)
            raise

    def check_unmodified_bindings(self,state):
        current=self.binding_snapshot(); expected=state['bindings_before']; targets={str(self.root/x) for x in self.p['bindings']}
        need(set(current)==set(expected),'Registry inventory changed')
        need(all(current[k]==v for k,v in expected.items() if k not in targets),'Foreign registry mutation')

    def rollback_targets(self,state,section,order):
        # Validate every target and backup before restoring the first byte.
        for rel in order:
            row=self.p[section][rel]; p=self.root/rel; plain(p)
            if p.exists():need(sha(p) in (row['before'],row['after']),'Foreign target blocks rollback '+rel)
            else:need(row['before'] is None,'Missing old target blocks rollback '+rel)
            if row['before'] is not None:
                bak=self.backup/rel; plain(bak)
                need(sha(bak)==row['before'] and state['metadata_before'][rel]['sha256']==row['before'],'Invalid backup '+rel)
        for rel in order:
            row=self.p[section][rel]; p=self.root/rel
            if row['before'] is None:
                if p.exists():p.unlink()
            else:
                meta=state['metadata_before'][rel]; atomic(p,(self.backup/rel).read_bytes(),meta,True)
                need(stable(metadata(p))==stable(meta),'Metadata restore mismatch '+rel)

    def rollback_bindings(self):
        state=self.state(); need(state['status'] in ('bindings_prepared','bindings_failed','registered_RF_off_default_capture_OFF','bindings_restored_RF_off'),'No binding transaction')
        idle(self.root); self.protected(); self.target_state('main_files','after'); self.check_unmodified_bindings(state)
        self.rollback_targets(state,'bindings',OLD_BINDINGS+NEW_BINDINGS)
        need(self.binding_snapshot()==state['bindings_before'],'Binding restore mismatch')
        state.update(status='bindings_restored_RF_off',bindings_restored_unix=time.time()); self.save(state); return state

    def rollback_main(self):
        state=self.state(); need(state['status'] in ('main_prepared','main_failed','main_installed_bindings_pending_RF_off','bindings_restored_RF_off','rolled_back_exact'),'Restore bindings FIRST')
        idle(self.root); self.protected()
        need(self.binding_snapshot()==state['bindings_before'],'Bindings must exactly match original before main rollback')
        self.rollback_targets(state,'main_files',(SOURCE,HEADER,MAIN)); self.protected(); idle(self.root)
        need(self.binding_snapshot()==state['bindings_before'],'Binding mutation during rollback')
        state.update(status='rolled_back_exact',rolled_back_unix=time.time()); self.save(state); return state

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--plan',required=True); p.add_argument('--plan-sha256',required=True)
    p.add_argument('--action',choices=['inspect','install-main','register','rollback-bindings','rollback-main'],default='inspect'); p.add_argument('--execute',action='store_true')
    a=p.parse_args(); need(a.action=='inspect' or a.execute,'Mutation requires --execute')
    t=Transaction(a.plan,a.plan_sha256); result=getattr(t,a.action.replace('-','_'))(); print(json.dumps(result,indent=2))
