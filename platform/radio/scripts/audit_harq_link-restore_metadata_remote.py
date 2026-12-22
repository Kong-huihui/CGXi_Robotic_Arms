"""Restore metadata only for this HARQ deployment; no recursive changes."""
import argparse,hashlib,json,os,stat
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('role',choices=['gnb','ue']);p.add_argument('backup');a=p.parse_args()
assert os.geteuid()==0
root=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'if a.role=='gnb'else'/home/kong/fix_oran/hardware_migration_20261113')
ran=root/'ran';backup=Path(a.backup)
assert backup.parent==root/'backups' and backup.name.startswith('harq-link-'+a.role+'-')
deployment=json.loads((backup/'deployment.json').read_text());assert deployment['phase']=='complete_default_off'
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
for proc in Path('/proc').glob('[0-9]*'):
    try:assert (proc/'comm').read_text().strip()not in ('nr-softmodem','nr-uesoftmodem'),'RF active'
    except (FileNotFoundError,ProcessLookupError):pass
neighbors={
 'openair1/PHY/NR_TRANSPORT/pucch_rx.c':'openair1/PHY/NR_TRANSPORT/nr_prach.c',
 'openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_uci.c':'openair2/LAYER2/NR_MAC_gNB/nr_mac_gNB.h',
 'openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c':'openair1/PHY/NR_UE_TRANSPORT/nr_ulsch_coding.c',
 'openair2/LAYER2/NR_MAC_UE/nr_ue_procedures.c':'openair2/LAYER2/NR_MAC_UE/mac_defs.h',
 'openair1/SCHED_NR_UE/pucch_uci_ue_nr.c':'openair1/SCHED_NR_UE/pucch_uci_ue_nr.h'}
changes=[]
for name,expected in deployment['after_sources'].items():
    path=ran/name;reference=ran/neighbors[name];saved=backup/'source'/name
    assert path.is_file() and not path.is_symlink() and reference.is_file()
    assert path.parent==reference.parent and digest(path)==expected
    before=path.stat();ref=reference.stat();saved_stat=saved.stat()
    changes.append((path,stat.S_IMODE(saved_stat.st_mode),ref.st_uid,ref.st_gid,reference,expected,before))
header=ran/'common/utils/nr/nr_harq_link_diag.h';reference=header.with_name('nr_common.h');ref=reference.stat()
assert digest(header)==deployment['header_sha256'] and not header.is_symlink()
changes.append((header,stat.S_IMODE(ref.st_mode),ref.st_uid,ref.st_gid,reference,digest(header),header.stat()))
target='nr-softmodem'if a.role=='gnb'else'nr-uesoftmodem';exe=ran/'build-dpdkrf'/target
reference=exe.parent/'liboai_dpdkrfdevif.so';ref=reference.stat();saved=backup/'outputs'/target
assert digest(exe)==deployment['after_outputs'][target]['sha256'] and not exe.is_symlink()
changes.append((exe,stat.S_IMODE(saved.stat().st_mode),ref.st_uid,ref.st_gid,reference,digest(exe),exe.stat()))
records=[]
for path,mode,uid,gid,reference,expected,before in changes:
    os.chown(path,uid,gid);os.chmod(path,mode);after=path.stat()
    assert digest(path)==expected and after.st_mtime_ns==before.st_mtime_ns
    records.append({'path':str(path),'reference':str(reference),'uid_gid_reference_reason':'No original uid/gid captured; parent-authorized adjacent untouched file reference.',
      'before':{'uid':before.st_uid,'gid':before.st_gid,'mode':oct(stat.S_IMODE(before.st_mode))},
      'after':{'uid':after.st_uid,'gid':after.st_gid,'mode':oct(stat.S_IMODE(after.st_mode))},
      'sha256':expected,'content_and_mtime_unchanged':True})
result={'role':a.role,'backup':str(backup),'metadata_only':True,'recursive':False,'files':records}
(backup/'metadata-restoration.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result))
