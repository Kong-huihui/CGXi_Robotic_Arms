"""Explicit --execute reads the idle UE build graph; no remote mutation."""
from pathlib import Path
import argparse, json, sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]))
import remote_ops

SCRIPT=r'''
from pathlib import Path
import hashlib,json,os,subprocess,shlex
R=Path('/home/kong/fix_oran/hardware_migration_20261113'); B=R/'ran/build-dpdkrf'
for p in Path('/proc').glob('[0-9]*'):
 try:
  c=(p/'comm').read_text().strip()
  assert c not in ('nr-uesoftmodem','nr-softmodem','lte-uesoftmodem','lte-softmodem'),('radio_active',p.name)
  if c.startswith('python'):
   assert not any(Path(a.decode(errors='replace')).name=='radio_session.py' for a in (p/'cmdline').read_bytes().split(b'\0') if a),('radio_supervisor',p.name)
 except (FileNotFoundError,ProcessLookupError):pass
def cmd(a):return subprocess.check_output(a,cwd=B,text=True,timeout=40)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
commands=cmd(['ninja','-t','commands','nr-uesoftmodem']).splitlines()
target=R/'ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c'
compile=[s for s in commands if '-c '+str(target) in s]
link=[s for s in commands if '-o' in shlex.split(s) and shlex.split(s)[shlex.split(s).index('-o')+1]=='nr-uesoftmodem']
assert len(compile)==len(link)==1
ca=shlex.split(compile[0]);obj=ca[ca.index('-o')+1]
deps=cmd(['ninja','-t','deps',obj]);paths=[target,B/obj,B/'openair1/PHY/nr_phy_common/libnr_phy_common.a',B/'nr-uesoftmodem',B/'CMakeCache.txt',B/'build.ninja',B/'.ninja_log',B/'.ninja_deps',R/'ran/executables/nr-ue.c',R/'backups/ue-cell-search-20261114T081852/stage/nr-ue.c.o']
paths += [R/'private/ue-sync-private-iq-20261114T093012/stage/libPHY_NR_UE.a',R/'private/ue-sync-private-iq-20261114T093012/stage/nr_initial_sync.c.o',R/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c',R/'ran/openair1/PHY/NR_UE_TRANSPORT/oai_sync_private_iq.h']
paths += [R/'private/ue-prach-linear-amp-20261114T103421/stage/libPHY_NR_UE.a',R/'private/ue-prach-linear-amp-20261114T103421/stage/nr_prach.c.o',R/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c',R/'ran/common/utils/oai_prach_linear_amp.h']
paths += [p.resolve() for p in B.glob('*.so*') if p.is_file()]
for a in shlex.split(link[0]):
 if a.endswith(('.o','.a','.so')):
  p=Path(a);p=p if p.is_absolute() else B/p
  if p.is_file():paths.append(p)
for line in deps.splitlines():
 if line.startswith('    '):
  p=Path(line.strip());p=p if p.is_absolute() else B/p
  if p.is_file():paths.append(p)
rows={str(p):{'sha256':sha(p),'size':p.stat().st_size,'mode':p.stat().st_mode&0o777,'uid':p.stat().st_uid,'gid':p.stat().st_gid,'mtime_ns':p.stat().st_mtime_ns} for p in sorted(set(paths))}
print(json.dumps({'status':'read_only_RF_off','compile':compile[0],'link':link[0],'object':obj,'archive_path':'openair1/PHY/nr_phy_common/libnr_phy_common.a','archive_members':cmd(['ar','t','openair1/PHY/nr_phy_common/libnr_phy_common.a']).splitlines(),'deps':deps,'protected':rows,'source_files':{str(p.relative_to(R/'ran')):p.read_text() for p in [target,*target.parent.glob('*.h')]},'pending_ninja':cmd(['ninja','-n','-v','nr-uesoftmodem'])}))
'''

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    if not args.execute:
        print('Plan: read-only UE process guard and build inventory, no remote writes.')
    else:
        c=remote_ops.connect('ue')
        try:
            i,o,e=c.exec_command('sudo -n python3 -B -',timeout=100)
            i.write(SCRIPT);i.flush();i.channel.shutdown_write()
            raw=o.read();err=e.read().decode(errors='replace');code=o.channel.recv_exit_status()
            result={'exit':code,'stderr':err,'result':json.loads(raw) if code==0 else raw.decode(errors='replace')}
            (HERE/'build-inventory.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
            assert code==0,err
            r=result['result']
            for name,content in r['source_files'].items():
                dst=HERE/'baseline'/name;dst.parent.mkdir(parents=True,exist_ok=True);dst.write_text(content,encoding='utf-8',newline='\n')
            print(json.dumps({'status':r['status'],'object':r['object'],'archive_members':len(r['archive_members']),'protected_files':len(r['protected'])}))
        finally:c.close()
