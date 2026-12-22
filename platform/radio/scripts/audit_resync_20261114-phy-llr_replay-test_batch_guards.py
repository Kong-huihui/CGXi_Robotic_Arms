"""Nine targeted new bundle guards only; no repeated decoder/queue tests."""
from pathlib import Path
import copy,hashlib,json,tempfile
from batch_replay import checked_bundle
from metadata import segmentation,decoder_selector
HERE=Path(__file__).resolve().parent;registry=HERE/'offline-registry.json'
own=json.loads(registry.read_text())['adapters']['own']['library_sha256'];passed=[]
with tempfile.TemporaryDirectory(prefix='llr-bundle-guards-') as temp:
 root=Path(temp);raw=bytes(235872*2);(root/'record-000.llr16').write_bytes(raw)
 c,k,z,f=segmentation(118896,1);q,rem=divmod(235872//6,c);offset=0;segments=[]
 for r in range(c):
  e=6*(q+(r>=c-rem));segments.append(dict(r=r,E=e,R=decoder_selector(e,1,z),llr_offset=offset));offset+=e
 provenance=dict(synthetic=True,exe_sha256='a'*64,decoder_library_sha256=own,source_sha256='b'*64)
 summary=dict(reserved=1,written=1,pending=0,io_errors=0,queue_full=0,invalid=0,quota_skips=0,max_records=12,max_llr_bytes=9600000)
 meta=dict(format='oai-llr-rv0-v1',record_id='record-000',input_domain='post_unscrambling_pre_deinterleave_int16_le',mcs_table=0,mcs=19,target_code_rate_x10=5170,
   first_rx=1,rv=0,clear_soft_history=True,input_shift=0,layers=1,Qm=6,decoder_return=0,all_tasks_joined=True,G=235872,A=118896,BG=1,C=c,K=k,Z=z,F=f,nb_rb=273,
   segments=segments,first_rE2=c-rem,llr_bytes=len(raw),llr_sha256=hashlib.sha256(raw).hexdigest(),llr_file='record-000.llr16',online_decode_success=[False]*c,
   online_processed_segments=0,online_tb_crc_ok=False,online_zero_pdu_rejected=False,online_accepted=False,max_iterations=8,tbslbrm=0,synthetic=True,copy_duration_ns=100)
 def write(p=provenance,s=summary,m=meta):
  pp=json.dumps(p).encode();(root/'provenance.json').write_bytes(pp);(root/'summary.json').write_text(json.dumps(s))
  mm=copy.deepcopy(m);mm['provenance_sha256']=hashlib.sha256(pp).hexdigest();(root/'record-000.json').write_text(json.dumps(mm))
 def rejected(name):
  try:checked_bundle(root,registry,True)
  except ValueError:passed.append(name)
  else:raise AssertionError(name)
 write();assert len(checked_bundle(root,registry,True)['records'])==1;passed.append('complete_synthetic_bundle')
 write(p=dict(provenance,decoder_library_sha256='c'*64));rejected('wrong_online_library')
 write(s=dict(summary,pending=1));rejected('pending_capture')
 write(s=dict(summary,io_errors=1));rejected('collector_io_error')
 write(s=dict(summary,written=0));rejected('collector_count_mismatch')
 write(m=dict(meta,online_accepted=True));rejected('inconsistent_online_result')
 write();(root/'record-999.llr16').write_bytes(b'');rejected('orphan_payload');(root/'record-999.llr16').unlink()
 write();bad=json.loads((root/'record-000.json').read_text());bad['provenance_sha256']='d'*64;(root/'record-000.json').write_text(json.dumps(bad));rejected('changed_provenance')
 write();(root/'record-000.json').unlink();rejected('no_finalized_record')
out={'passed':len(passed),'cases':passed,'RF':False,'decoder_executed':False,'scope':'Only new bundle-completeness/provenance guards; existing decoder tests not repeated.'}
(HERE/'batch-guard-tests.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out))
