"""Prepare a header-only sampling extension locally; never deploys."""
import difflib,hashlib,json
from pathlib import Path
root=Path(__file__).resolve().parent;out=root/'stride31';out.mkdir(exist_ok=True)
before=(root/'nr_harq_link_diag.h').read_text(encoding='utf8');after=before
def replace(old,new):
    global after
    assert after.count(old)==1,old[:80]
    after=after.replace(old,new,1)
replace('static nr_harq_link_state_t nr_hq_state;','''static nr_harq_link_state_t nr_hq_state;
/* Set before modem worker threads are created; immutable after constructor. */
static int nr_hq_sample_stride = 128;
static inline int nr_hq_parse_stride(const char *text)
{
  if (!text || !strcmp(text, "128")) return 128;
  if (!strcmp(text, "31")) return 31;
  return 0;
}''')
replace('&& feedback_frame >= 0 && feedback_frame < 1024 && !(feedback_frame & 127);',
        '''&& feedback_frame >= 0 && feedback_frame < 1024
      && (nr_hq_sample_stride == 128 ? !(feedback_frame & 127)
                                    : feedback_frame % nr_hq_sample_stride == 0);''')
replace('"HARQ_LINK_STATUS site=%s state=%s cpu=%d policy=%d affinity_rc=%d nice_rc=%d"',
        '"HARQ_LINK_STATUS site=%s state=%s sample_stride=%d sample_offset=0 cpu=%d policy=%d affinity_rc=%d nice_rc=%d"')
replace('OAI_HARQ_DIAG_SITE, state, cpu, sched_getscheduler(0), affinity_rc, nice_rc,',
        'OAI_HARQ_DIAG_SITE, state, nr_hq_sample_stride, cpu, sched_getscheduler(0), affinity_rc, nice_rc,')
replace('  nr_hq_state.mono_base_ns = nr_hq_now(CLOCK_MONOTONIC_RAW);','''  nr_hq_sample_stride = nr_hq_parse_stride(getenv("OAI_HARQ_LINK_STRIDE"));
  if (!nr_hq_sample_stride) {
    nr_hq_print_status("disabled_invalid_stride", OAI_HARQ_DIAG_CPU, -1, -1);
    return;
  }
  nr_hq_state.mono_base_ns = nr_hq_now(CLOCK_MONOTONIC_RAW);''')
(out/'nr_harq_link_diag.h').write_text(after,encoding='utf8',newline='\n')
name='common/utils/nr/nr_harq_link_diag.h'
patch=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),'a/'+name,'b/'+name,n=4))
(out/'harq-stride31-header.patch').write_text(patch,encoding='utf8',newline='\n')
manifest={'status':'Local prototype only; no deployment or executable build.',
 'header_before_sha256':hashlib.sha256(before.encode()).hexdigest(),
 'header_after_sha256':hashlib.sha256(after.encode()).hexdigest(),
 'patch_sha256':hashlib.sha256(patch.encode()).hexdigest(),
 'default':'128, exact same sampled frames and off-path branch behavior as current header.',
 'enable':'OAI_HARQ_LINK_DIAG=1 and OAI_HARQ_LINK_STRIDE=31 in both modem environments.',
 'invalid':'Only exact strings31/128 accepted; missing means128; invalid while enabled disables the collector with an explicit status line. Disabled diagnostic ignores stride and creates no thread.',
 'cli_plan':{'radio_session.py':'Add --harq-link-stride choices=[31,128], default128. Nondefault requires --harq-link-diag; reject nondefault with pipeline variant until its saved header hash is proven compatible. Set OAI_HARQ_LINK_STRIDE only alongside DIAG=1.',
             'platform_control.py':'Same choices/default; require diagnostic enabled if31; pass identical flag to both role launch commands. Do not alter actor/worker/RF options.',
             'analysis':'Require all five ready/running collector sites to report identical sample_stride. Legacy logs lacking field are explicitly treated as legacy128; new31 runs require field31 on every site. Mismatch invalidates cross-run sampling-rate comparison.'},
 'sampling':{'frames_per_1024':{'128':8,'31':34},'warning':'31 is coprime with usual16/32frame periods but resets at SFN wrap; sample frames1023 and0 are adjacent across wrap. This is still deterministic, not random.',
             'queue':'No record or queue layout change.250mscollector period can include two selected frames across1023->0 wrap. Current SISO traffic contributes far fewer than512 records/TU even for both frames; counters remain mandatory.'},
 'build':'After parent RF-off authorization, apply same header-only patch to both main source trees and rebuild complete targets nr-softmodem/nr-uesoftmodem j2 with current pipeline3. Old D5 package remains unchanged and unsupported for31.'}
(out/'design.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')
print(json.dumps(manifest,indent=2))
