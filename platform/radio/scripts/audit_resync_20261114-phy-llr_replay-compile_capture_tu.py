"""Full candidate TU in isolated vendor scratch; supplement only SHA-matched headers.
Never connects ownUE/ownGNb or edits a checkout. No RF or linker installation.
"""
from pathlib import Path
import hashlib,json,re,shlex,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
guard=json.loads((ROOT/'audit_resync_20261114/timing/deployed-manifest.json').read_text())['source_hashes']
previous=json.loads((HERE.parent/'fo_continuous/scratch-test-results.json').read_text())
base=previous['commands']['full_tu'];c=connect('vendor_gnb');gnb=None;gs=None;receipt={'RF':False,'ownUE_connected':False,'ownGNb_connected':False,'production_modified':False,'fetched_headers':[],'attempts':[]}
def run(cmd):
 _,o,e=c.exec_command(shlex.join(cmd),timeout=60);out=o.read().decode();err=e.read().decode();return dict(exit=o.channel.recv_exit_status(),stdout=out,stderr=err)
try:
 r=run(['mktemp','-d','/tmp/oran-llr-capture-tu.XXXXXX']);assert r['exit']==0
 stage=r['stdout'].strip();assert stage.startswith('/tmp/oran-llr-capture-tu.');receipt['stage']=stage
 with c.open_sftp() as s:
  made={stage}
  def put_bytes(relative,raw):
   remote=stage+'/'+relative;parent=stage
   for part in relative.split('/')[:-1]:
    parent+='/'+part
    if parent not in made:s.mkdir(parent,0o700);made.add(parent)
   with s.open(remote,'wb') as f:f.write(raw)
  put_bytes('nr_dlsch_decoding.c',(HERE/'capture_preview/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c').read_bytes())
  put_bytes('common/utils/nr/nr_private_llr_capture.h',(HERE/'nr_private_llr_capture.h').read_bytes())
  h=(ROOT/'audit_harq_link/stride31/nr_harq_link_diag.h').read_bytes();assert hashlib.sha256(h).hexdigest()==guard['common/utils/nr/nr_harq_link_diag.h'];put_bytes('common/utils/nr/nr_harq_link_diag.h',h)
  cmd=[v.replace(previous['stage']+'/nr_phy_common.c',stage+'/nr_dlsch_decoding.c').replace(previous['stage']+'/nr_phy_common.o',stage+'/nr_dlsch_decoding.o').replace('-I'+previous['stage'],'-I'+stage) for v in base]
  cmd[cmd.index('cc')+1:cmd.index('cc')+1]=['-I'+stage+'/openair1','-I'+stage+'/openair2','-I'+stage+'/common/utils']
  for attempt in range(30):
   r=run(cmd);receipt['attempts'].append(r)
   if r['exit']==0:break
   m=re.search(r'fatal error: ([^:]+): No such file or directory',r['stderr'])
   if not m:break
   missing=m.group(1);matches=[k for k in guard if k==missing or k.endswith('/'+missing)]
   if len(matches)!=1:receipt['stop_reason']={'missing':missing,'guard_matches':matches};break
   relative=matches[0];supplier='/home/oi/lfq/oiwireless-ran-agent/'+relative
   local_candidates=[HERE/'own_snapshot/ran'/relative,HERE/'private/capture_tu_headers'/relative,HERE.parent/'sync_replay/private/headers'/relative,ROOT/'audit_resync_20261114/timing/source/ue'/relative]
   raw=None;source='supplier_readonly'
   for local in local_candidates:
    if local.is_file() and hashlib.sha256(local.read_bytes()).hexdigest()==guard[relative]:raw=local.read_bytes();source=str(local.relative_to(ROOT));break
   if raw is None:
    try:
     with s.open(supplier,'rb') as f:raw=f.read()
    except FileNotFoundError:raw=None
   actual=hashlib.sha256(raw).hexdigest() if raw is not None else None
   if actual!=guard[relative]:
    if gnb is None:gnb=connect('gnb');gs=gnb.open_sftp();receipt['ownGNb_connected']=True
    with gs.open('/home/yuzhuo/fix_oran/hardware_migration_20261113/ran/'+relative,'rb') as f:raw=f.read()
    source='own_gnb_readonly_mirror';actual=hashlib.sha256(raw).hexdigest()
    if actual!=guard[relative]:receipt['stop_reason']={'missing':missing,'sha256':actual,'required':guard[relative],'mismatch':True};break
   target=HERE/'private/capture_tu_headers'/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
   put_bytes(relative,raw);receipt['fetched_headers'].append({'relative':relative,'sha256':actual,'matches_ownUE_guard':True,'source':source})
  receipt['command']=cmd;receipt['full_translation_unit_passed']=receipt['attempts'][-1]['exit']==0
  if receipt['full_translation_unit_passed']:
   for name,path in [('baseline',ROOT/'audit_vendor_rf/quantization_own_ue_source/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c')]:
    raw=path.read_bytes();assert hashlib.sha256(raw).hexdigest()==guard['openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'];put_bytes(name+'.c',raw)
    baseline_cmd=[v.replace(stage+'/nr_dlsch_decoding.c',stage+'/'+name+'.c').replace(stage+'/nr_dlsch_decoding.o',stage+'/'+name+'.o') for v in cmd]
    receipt[name+'_compile']=run(baseline_cmd)
   r=run(['sha256sum',stage+'/nr_dlsch_decoding.o',stage+'/baseline.o']);receipt['object_sha256']=r['stdout']
  receipt['candidate_source_sha256']=hashlib.sha256((HERE/'capture_preview/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c').read_bytes()).hexdigest()
  receipt['header_sha256']=hashlib.sha256((HERE/'nr_private_llr_capture.h').read_bytes()).hexdigest()
finally:
 if gs:gs.close()
 if gnb:gnb.close()
 c.close();(HERE/'capture-tu-build.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'full_translation_unit_passed':receipt.get('full_translation_unit_passed'),'stop_reason':receipt.get('stop_reason'),'last_attempt':receipt.get('attempts',[])[-1:] ,'fetched_headers':receipt['fetched_headers']},indent=2))
