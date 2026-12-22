"""Summarize first-transmission failures and inferencing without inferring which radio missed a grant."""
from pathlib import Path
import json,hashlib,re,statistics
from result import APP,WORK,HERE

def main():
    rows=[]
    for path in sorted((WORK/'private_snapshots/recent').glob('blind*/gnb/ul-outcome-final.json')):
        case=path.parents[1].name
        obj=json.loads(path.read_bytes())
        buckets=[x for x in obj.get('buckets',[]) if x['window']=='all' and x['round']==0]
        rates={}
        for slot in sorted({x['slot'] for x in buckets}):
            b=[x for x in buckets if x['slot']==slot]
            rates[slot]={k:sum(x[k] for x in b) for k in ['ok','fail','dtx']}
        logs=path.parents[1]/'ue/radio.log'
        markers=re.findall(r'DPDKRF_UE_SYNC_IQ_GAIN [^\n]*?peak_input=(\d+)',logs.read_text(errors='ignore')) if logs.exists() else []
        rows.append(dict(case=case,first_tx_all_warmup_included=rates,sync_input_peaks=[int(x) for x in markers[:6]],
                         source_sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    evidence=APP/'evidence/blind40_replay/timeout-packet-diagnosis.json'
    bad=json.loads(evidence.read_bytes())
    diag={'runs':rows,'packet_match':{'case':bad['case'],'request_id':bad['request_id'],'clock_error_bound_ms':bad['clock_error_bound_ms'],
          'uplink_matched_packets':bad['matched']['ue']['matched_packets'],
          'max_uplink_relative_ms':max(bad['matched']['ue']['approx_delay_ms']),
          'unmatched_count':len(bad['matched']['ue']['unmatched_packets']),'source_sha256':hashlib.sha256(evidence.read_bytes()).hexdigest()},
          'scope':'gNB PUSCH receiver DTX is a missing expected transmission at the receiver. It does not identify the failing TX, grant, receiver or external interference. Grant adaptation and RF channel may vary between starts. Old X310 30s sample is a short reference, not a long-run guarantee.'}
    (HERE/'radio-diagnosis.json').write_text(json.dumps(diag,indent=2)+'\n',newline='\n')
if __name__=='__main__':main()
