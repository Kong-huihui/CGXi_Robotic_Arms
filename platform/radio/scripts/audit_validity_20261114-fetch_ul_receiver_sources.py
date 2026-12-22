"""One read-only authorized maintenance connection; raw source stays private."""
from pathlib import Path
import base64,hashlib,json,shlex,sys,time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from remote_ops import connect
REMOTE='''from pathlib import Path
import base64,hashlib,json,subprocess,time
r=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113/ran')
main=r/'build-dpdkrf/nr-softmodem'
for p in Path('/proc').iterdir():
 if not p.name.isdigit():continue
 try:
  if (p/'exe').resolve()==main:raise RuntimeError('Own radio active: refuse maintenance read')
 except (FileNotFoundError,PermissionError):pass
main_before=hashlib.sha256(main.read_bytes()).hexdigest()
try:paths=subprocess.check_output(['rg','--files',str(r/'openair1')],text=True).splitlines()
except FileNotFoundError:paths=[str(p) for p in (r/'openair1').rglob('*') if p.is_file() and p.suffix in ('.c','.h')]
names={'nr_ulsch_demodulation.c','nr_ul_channel_estimation.c','nr_ulsch_llr_computation.c','nr_ulsch.c','nr_ulsch_decoding.c','nr_ulsch_ue.c','nr_gold.c','nr_refsig.h','nr_sch_dmrs.c','nr_sch_dmrs.h','dmrs_nr.c','dmrs_nr.h','ul_ref_seq_nr.c','ul_ref_seq_nr.h','nr_modulation.c','nr_modulation.h'}
chosen=[Path(p) for p in paths if Path(p).name in names or ('NR_REFSIG' in p and ('dmrs' in Path(p).name or 'gold' in Path(p).name))]
assert 0<len(chosen)<40
out={}
for p in chosen:
 assert p.resolve().is_relative_to(r)
 a=p.stat();b=p.read_bytes();z=p.stat();assert (a.st_size,a.st_mtime_ns)==(z.st_size,z.st_mtime_ns)
 out[str(p.relative_to(r))]={'sha256':hashlib.sha256(b).hexdigest(),'size':len(b),'mtime_ns':a.st_mtime_ns,'base64':base64.b64encode(b).decode()}
main_after=hashlib.sha256(main.read_bytes()).hexdigest();assert main_before==main_after
print(json.dumps({'read_unix_ns':time.time_ns(),'root':str(r),'main_sha256':main_before,'git_head':subprocess.check_output(['git','-C',str(r),'rev-parse','HEAD'],text=True).strip(),'files':out}))
'''
def main():
 client=connect('gnb')
 try:
  _,out,err=client.exec_command('sudo -n taskset -c 0 nice -n 19 python3 -c '+shlex.quote(REMOTE),timeout=45)
  raw=out.read();error=err.read();status=out.channel.recv_exit_status()
  assert status==0,('Read-only source fetch failed',status,error.decode(errors='replace')[:200])
  data=json.loads(raw)
 finally:client.close()
 folder=ROOT/'private_snapshots/ul_receiver_source_20261116'
 for rel,entry in data['files'].items():
  b=base64.b64decode(entry.pop('base64'));assert hashlib.sha256(b).hexdigest()==entry['sha256']
  p=folder/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
 data['raw_local_root']=str(folder)
 proof=ROOT/'audit_validity_20261114/ul-receiver-source-provenance-20261116.json';proof.write_text(json.dumps(data,indent=2)+'\n',encoding='utf8')
 print(json.dumps({'ssh_closed':True,'file_count':len(data['files']),'main_sha256':data['main_sha256'],'proof':str(proof)}))
if __name__=='__main__':main()
