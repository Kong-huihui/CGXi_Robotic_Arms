"""Reference-only: explicitly refuse unsupported multi-QoS modification via NGAP failure."""
from pathlib import Path
import os
assert os.geteuid()!=0
r=Path(__file__).resolve().parents[1]
p=r/'reference-gnb/openair2/RRC/NR/rrc_gNB_NGAP.c'
s=p.read_text()
needle='''int rrc_gNB_process_NGAP_PDUSESSION_MODIFY_REQ(const ngap_pdusession_modify_req_t *req, instance_t instance)
{
  gNB_RRC_INST *rrc = RC.nrrrc[instance];'''
assert s.count(needle)==1
replacement=needle+'''

  /* Diagnostic reference build only. Do not acknowledge unsupported QoS flows
   * or change the user's core policy: report failure and keep the existing bearer. */
  if (getenv("DPDKRF_REFERENCE_SINGLE_QOS")) {
    DevAssert(req->nb_pdusessions_tomodify <= NGAP_MAX_PDU_SESSION);
    for (int i = 0; i < req->nb_pdusessions_tomodify; ++i) {
      if (req->pdusession[i].pdusessionTransfer.nb_qos != 1) {
        LOG_W(NR_RRC, "REFERENCE_ONLY: refusing unsupported multi-QoS modification; existing bearer retained\\n");
        ngap_cause_t cause = {.type = NGAP_CAUSE_RADIO_NETWORK, .value = NGAP_CAUSE_RADIO_NETWORK_UNSPECIFIED};
        rrc_gNB_ngap_pdusession_mod_failure(rrc->module_id, req, cause);
        return -1;
      }
    }
  }
'''
p.write_text(s.replace(needle,replacement))
print('Added explicit NGAP failure for unsupported reference multi-QoS request')
