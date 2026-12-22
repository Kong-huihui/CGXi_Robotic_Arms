"""Generate a separate offline adapter with packed-input aggregates only.

The original tested adapters/registry remain intact. Exact actual library CRC,
zero-PDU, abort, segmentation and payload code is retained. Statistics execute
only in this serial offline process, immediately before the unchanged kernel.
"""
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent

def generate():
    source=(HERE/'decoder_adapter.c').read_text()
    def replace(old,new):
        nonlocal source
        if source.count(old)!=1:raise ValueError('Adapter anchor changed '+old[:80])
        source=source.replace(old,new)
    replace('static decode_abort_t *current_abort;','''static decode_abort_t *current_abort;
/* Offline-only readback; excluded puncture/filler would otherwise dominate
 * zero/+127 counts. Boundary occupancy is not proof each value saturated. */
static unsigned diagnostic_K, diagnostic_F;
typedef struct { unsigned observed,data_samples,negative,zero,positive,minus128,plus127;
  unsigned puncture_nonzero,filler_not127,max_abs; long long sum,sum_abs; } packed_stats_t;
static packed_stats_t packed_stats[MAX_CB];''')
    replace('  digest(llr,n,packed_digest[current_cb]);','''  digest(llr,n,packed_digest[current_cb]);
  packed_stats_t *d=&packed_stats[current_cb];d->observed=1;
  if(diagnostic_K>n || diagnostic_F>diagnostic_K || 2*p->Z>diagnostic_K-diagnostic_F)fail("diagnostic region mismatch");
  for(unsigned i=0;i<n;i++){
    int x=llr[i];
    if(i<2*p->Z){d->puncture_nonzero+=x!=0;continue;}
    if(i>=diagnostic_K-diagnostic_F && i<diagnostic_K){d->filler_not127+=x!=127;continue;}
    unsigned ax=x<0?-x:x;d->data_samples++;d->negative+=x<0;d->zero+=x==0;d->positive+=x>0;
    d->minus128+=x==-128;d->plus127+=x==127;d->sum+=x;d->sum_abs+=ax;if(ax>d->max_abs)d->max_abs=ax;
  }''')
    replace('  uint64_t began=mono_ns();int result=decode(&slot);','  diagnostic_K=K;diagnostic_F=F;\n  uint64_t began=mono_ns();int result=decode(&slot);')
    old='''  for(unsigned r=0;r<C;r++)printf("%s{\\"r\\":%u,\\"completed\\":%s,\\"crc_ok\\":%s,\\"iterations\\":%d,\\"kernel_calls\\":%d,\\"packed8_sha256\\":\\"%s\\"}",r?",":"",r,success[r]?"true":"false",success[r]?(cbcrc[r]?"true":"false"):"null",iters[r],calls[r],packed_digest[r]);'''
    new='''  for(unsigned r=0;r<C;r++){
    packed_stats_t *d=&packed_stats[r];
    printf("%s{\\"r\\":%u,\\"completed\\":%s,\\"crc_ok\\":%s,\\"iterations\\":%d,\\"kernel_calls\\":%d,\\"packed8_sha256\\":\\"%s\\",\\"packed8_statistics\\":{\\"observed\\":%u,\\"data_samples\\":%u,\\"negative\\":%u,\\"zero\\":%u,\\"positive\\":%u,\\"minus128\\":%u,\\"plus127\\":%u,\\"sum\\":%lld,\\"sum_abs\\":%lld,\\"max_abs\\":%u,\\"puncture_nonzero\\":%u,\\"filler_not127\\":%u,\\"filler_puncture_excluded\\":true,\\"boundary_not_proven_saturation\\":true}}",r?",":"",r,success[r]?"true":"false",success[r]?(cbcrc[r]?"true":"false"):"null",iters[r],calls[r],packed_digest[r],d->observed,d->data_samples,d->negative,d->zero,d->positive,d->minus128,d->plus127,d->sum,d->sum_abs,d->max_abs,d->puncture_nonzero,d->filler_not127);
  }'''
    replace(old,new)
    target=HERE/'decoder_adapter_diagnostics.c';target.write_bytes(source.encode())
    report={'base_adapter_source_sha256':hashlib.sha256((HERE/'decoder_adapter.c').read_bytes()).hexdigest(),
      'diagnostic_adapter_source_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'production_changes':False,'library_changes':False,
      'statistics_only':['signed counts/sums at actual packed8 kernel entry','puncture/filler consistency','non-filler/puncture +/- boundary occupancy'],
      'validation':'Pending isolated compile and targeted result-equivalence tests; original adapters unchanged.'}
    (HERE/'offline-diagnostics-source.json').write_text(json.dumps(report,indent=2)+'\n');return report

if __name__=='__main__':print(json.dumps(generate(),indent=2))
