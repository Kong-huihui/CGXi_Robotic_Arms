"""Pure local transform for a private diagnostic library. No production writes."""
import hashlib,json,difflib
from pathlib import Path
OUT=Path(__file__).parent;ROOT=OUT.parent
base=(ROOT/'vendor_rf_ue_control.h').read_bytes()
assert hashlib.sha256(base).hexdigest()=='25d0323465f39969e209242fb03f4ef922ee5088984b1ea925af8fb4c00d521c'
s=base.decode()
def once(old,new):
 global s
 assert s.count(old)==1,old;s=s.replace(old,new,1)
helper='''/* Private diagnostic extension: normal-work51 only, explicitly enabled.
 * It does not authorize stop/restart/reboot/calibration or any persistent field.
 * No request ID exists: acceptance counts a matching-envelope observation,
 * not proof that the hardware applied the normal-work command. */
static _Atomic unsigned uec_probe_queued, uec_probe_sent, uec_probe_observed;
static int uec_probe_normal_message(const PC_MSG_SET_HW *p) {
  const char *v=getenv("DPDKRF_DIAGNOSTIC_NORMAL_ONCE");
  if(!v || strcmp(v,"1") || p->debugMode!=51) return 0;
  PC_MSG_SET_HW rest=*p;
  rest.header=rest.cmd=rest.tail=rest.crc=rest.debugMode=0;
  const unsigned char *b=(const unsigned char *)&rest;
  for(unsigned i=0;i<sizeof(rest);i++) if(b[i]) return 0;
  return 1;
}
void dpdkrf_probe_normal_counters(unsigned out[3]) {
  out[0]=atomic_load(&uec_probe_queued);out[1]=atomic_load(&uec_probe_sent);
  out[2]=atomic_load(&uec_probe_observed);
}
'''
once('static int uec_safe(const PC_MSG_SET_HW *p) {',helper+'\nstatic int uec_safe(const PC_MSG_SET_HW *p) {')
once('  rest.header=rest.cmd=rest.tail=rest.crc=0;','  rest.header=rest.cmd=rest.tail=rest.crc=0;\n  if(p->debugMode) {\n    if(!uec_probe_normal_message(p)) return 0;\n    rest.debugMode=0;\n  }')
once('    if(!uec_safe(p)) uec_fail("unsupported_non_idempotent_command");','''    if(!uec_safe(p)) uec_fail("unsupported_non_idempotent_command");
    if(p->debugMode==51 && atomic_fetch_add(&uec_probe_queued,1)!=0)
      uec_fail("diagnostic_normal_repeat_forbidden");''')
once('  if(now<uec_due_ns) return NULL;','''  if(uec_attempts && gDpdkCtrl[uec_index%128].debugMode==51) return NULL; /* never retransmit normal51 */
  if(now<uec_due_ns) return NULL;''')
once('  uec_attempts++;__atomic_add_fetch(&uec_attempts_total,1,__ATOMIC_RELAXED);','''  if(gDpdkCtrl[uec_index%128].debugMode==51) {
    if(atomic_fetch_add(&uec_probe_sent,1)!=0) uec_fail("diagnostic_normal_tx_repeat");
    fprintf(stderr,"DPDKRF_DIAGNOSTIC_NORMAL_ONCE attempt=1 no_retry=1 debugMode=51 other_mutation_fields=0\\n");
  }
  uec_attempts++;__atomic_add_fetch(&uec_attempts_total,1,__ATOMIC_RELAXED);''')
once('  uec_pending=0;\n  return 1;','''  if(gDpdkCtrl[uec_index%128].debugMode==51) atomic_fetch_add(&uec_probe_observed,1);
  uec_pending=0;
  return 1;''')
target=OUT/'normal_once_candidate';target.mkdir(exist_ok=True)
(target/'vendor_rf_ue_control.h').write_text(s,encoding='utf-8',newline='')
(target/'normal-once.patch').write_text(''.join(difflib.unified_diff(base.decode().splitlines(True),s.splitlines(True),fromfile='original/vendor_rf_ue_control.h',tofile='private-diagnostic/vendor_rf_ue_control.h')),encoding='utf-8')
d=dict(base_sha256=hashlib.sha256(base).hexdigest(),candidate_sha256=hashlib.sha256((target/'vendor_rf_ue_control.h').read_bytes()).hexdigest(),scope='Private scratch lower only; production lower60ec must remain unchanged',default='Normal51 rejected unless DPDKRF_DIAGNOSTIC_NORMAL_ONCE=1',allowed_payload='Zeroed PC_MSG_SET_HW with debugMode51 only; normal envelope added by existing reliable queue',max_transmissions=1,postcondition_limit='No transactionID. Observed ACK/state is not proof of applied normal mode. Outcome after cancellation may be unknown.',forbidden=['debugMode31/71/81/91/3824','rebootHw','saveDefault','calibration','radioKeepAlive changes','gain/frequency/rate/trigger mixed with normal51'])
(target/'manifest.json').write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8')
print(json.dumps(d))
