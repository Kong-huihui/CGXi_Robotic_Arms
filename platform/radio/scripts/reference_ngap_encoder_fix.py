"""Fix duplicate, uninitialized AMF-ID IE in the vendor Modify Response encoder."""
from pathlib import Path
r=Path(__file__).resolve().parents[1]
p=r/'reference-gnb/openair3/NGAP/ngap_gNB_pdu_session_management.c'
s=p.read_text()
start=s.index('int ngap_gNB_pdusession_modify_resp(')
end=s.index('/** @brief PDU Session Resource Release Response Transfer',start)
section=s[start:end]
bad='    ie = (NGAP_PDUSessionResourceModifyResponseIEs_t *)calloc(1, sizeof(NGAP_PDUSessionResourceModifyResponseIEs_t));\n'
assert section.count(bad)==1
section=section.replace(bad,'')
extra='    asn1cSeqAdd(&out->protocolIEs.list, ie);\n'
assert section.count(extra)==1
section=section.replace(extra,'')
section=section.replace('      NGAP_PDUSessionResourceModifyUnsuccessfulTransfer_t *pdusessionTransfer_p = NULL;\n','')
section=section.replace('ASN_STRUCT_FREE_CONTENTS_ONLY(asn_DEF_NGAP_PDUSessionResourceModifyUnsuccessfulTransfer, pdusessionTransfer_p);','ASN_STRUCT_FREE_CONTENTS_ONLY(asn_DEF_NGAP_PDUSessionResourceModifyUnsuccessfulTransfer, &pdusessionTransfer);')
p.write_text(s[:start]+section+s[end:])
print('Fixed duplicate AMF-ID IE and temporary transfer cleanup in reference encoder')
