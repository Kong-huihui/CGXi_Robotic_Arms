"""Generate reviewable local patches only. Does not deploy or start RF."""
from pathlib import Path
import difflib,json

root=Path(__file__).resolve().parent
header=root/'nr_phase_diag.h'
targets={
 'openair1/PHY/NR_TRANSPORT/pucch_rx.c':(
  '  gNB->bad_pucch += no_conf;',
  '''  if (pucch_pdu->bit_len_harq > 0) {
    static nr_phase_diag_state_t phase_pucch0;
    nr_phase_diag_record(&phase_pucch0, "PUCCH0_HARQ_BUNDLE", frame, slot, no_conf);
  }
  gNB->bad_pucch += no_conf;'''),
 'openair1/SCHED_NR/phy_procedures_nr_gNB.c':(
  '  if (dB_fixed_x10(pusch_vars->ulsch_power_tot) < dB_fixed_x10(pusch_vars->ulsch_noise_power_tot) + gNB->pusch_thres) {',
  '''  if (nr_phase_diag_enabled()) {
    static nr_phase_diag_state_t phase_pusch;
    nr_phase_diag_record(&phase_pusch,
                       "PUSCH_DTX",
                       ulsch->frame,
                       ulsch->slot,
                       dB_fixed_x10(pusch_vars->ulsch_power_tot)
                           < dB_fixed_x10(pusch_vars->ulsch_noise_power_tot) + gNB->pusch_thres);
  }
  if (dB_fixed_x10(pusch_vars->ulsch_power_tot) < dB_fixed_x10(pusch_vars->ulsch_noise_power_tot) + gNB->pusch_thres) {'''),
 'openair1/SCHED_NR_UE/phy_procedures_nr_ue.c':(
  '      if (pbchSuccess != 0)\n',
  '''      static nr_phase_diag_state_t phase_pbch;
      nr_phase_diag_record(&phase_pbch, "PBCH", proc->frame_rx, proc->nr_slot_rx, pbchSuccess != 0);
      if (pbchSuccess != 0)
''')
}
patches={role:[] for role in ('gnb','ue')}
manifest=[]
header_dest='common/utils/nr/nr_phase_diag.h'
for role in patches:
 patches[role].extend(difflib.unified_diff([],header.read_text().splitlines(keepends=True),fromfile='/dev/null',tofile='b/'+header_dest))
for relative,(old,new) in targets.items():
 role='ue' if 'SCHED_NR_UE' in relative else 'gnb'
 # Current gNB and UE PHY share this source; deployment must use git apply --check.
 original=(root/'gnb'/relative).read_text()
 expected=2 if relative.endswith('pucch_rx.c') else 1
 assert original.count(old)==expected,(relative,original.count(old))
 changed=original.replace(old,new,1)
 first=changed.index('#include ')
 changed=changed[:first]+'#include "common/utils/nr/nr_phase_diag.h"\n'+changed[first:]
 target=root/'preview'/role/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(changed)
 patches[role].extend(difflib.unified_diff(original.splitlines(keepends=True),changed.splitlines(keepends=True),fromfile='a/'+relative,tofile='b/'+relative))
 manifest.append({'role':role,'file':relative,'changes':'one call-site plus header include'})
for role,lines in patches.items():
 (root/(role+'-phase-diagnostic.patch')).write_bytes(''.join(lines).encode('utf-8'))
 p=root/'preview'/role/header_dest;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(header.read_text())
(root/'phase-preview-manifest.json').write_text(json.dumps(manifest,indent=2))
print('Local previews/patches generated; remote source unchanged.')
