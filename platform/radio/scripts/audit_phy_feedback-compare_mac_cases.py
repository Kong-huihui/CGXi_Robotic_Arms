"""Compare existing128-frame MAC counters; no remote operations."""
import argparse
import json
import re
import statistics
from pathlib import Path
from parse_rate_diag import parse, COUNTERS


def analyze(case):
    path=Path('private_snapshots/recent')/case/'gnb/radio.log'
    text=path.read_text(encoding='utf-8',errors='replace')
    parsed=parse(path)
    current,byline={},{}
    pattern=r'UE ([0-9a-f]+): dlsch_rounds ([0-9/]+), dlsch_errors (\d+), pucch0_DTX (\d+) \(SNR ([^)]*)\), BLER ([0-9.]+) MCS \(\d+\) (\d+)'
    for line_no,line in enumerate(text.splitlines(),1):
        m=re.search(pattern,line)
        if m:
            current[m[1]]={'rounds':list(map(int,m[2].split('/'))),'errors':int(m[3]),'dtx':int(m[4]),
                           'snr':m[5],'bler':float(m[6]),'mcs':int(m[7])}
        if 'OAI_MAC_RATE_DIAG'in line:
            m=re.search(r'rnti=([0-9a-f]+)',line)
            if m and m[1]in current:byline[line_no]=dict(current[m[1]])
    rows={(r['rnti'],r['absolute_frame']):{**r,**byline.get(r['line'],{})}for r in parsed['rows']}
    for interval in parsed['intervals']:
        old=rows[(interval['rnti'],interval['from_absolute_frame'])]
        new=rows[(interval['rnti'],interval['to_absolute_frame'])]
        interval.update(mcs=new.get('mcs'),bler=new.get('bler'),snr=new.get('snr'))
        if 'dtx'in old and 'dtx'in new:
            interval.update(dtx_delta=new['dtx']-old['dtx'],first_retry_delta=new['rounds'][1]-old['rounds'][1],
                            error_delta=new['errors']-old['errors'])
    active=[r for r in parsed['intervals']if r['rlc_pdu_mbps']>5]
    if not active:raise ValueError('No active MAC rate intervals: '+case)
    start=min(r['from_absolute_frame']for r in active)
    def aggregate(intervals):
        dt=sum(r['seconds']for r in intervals)
        d={k:sum(r['delta'][k]for r in intervals)for k in COUNTERS}
        snr=[float(re.match(r'(-?\d+(?:\.\d+)?)',r['snr'])[1])for r in intervals]
        return {'seconds':dt,'samples':len(intervals),
                'MCS_median':statistics.median(r['mcs']for r in intervals),
                'MCS_min':min(r['mcs']for r in intervals),'MCS_max':max(r['mcs']for r in intervals),
                'BLER_median':statistics.median(r['bler']for r in intervals),
                'new_pdsch_per_s':d['new_pdsch']/dt,'all_pdsch_per_s':(d['new_pdsch']+d['retx_pdsch'])/dt,
                'average_new_PRB':d['new_rb']/d['new_pdsch'],'average_TBS_bytes':d['tbs_bytes']/d['new_pdsch'],
                'RLC_Mbps':d['rlc_pdu_bytes']*8/dt/1e6,
                'HARQ_RB_fraction':d['retx_rb']/(d['retx_rb']+d['new_rb']),
                'first_retry_per_newtx':sum(r.get('first_retry_delta',0)for r in intervals)/d['new_pdsch'],
                'DTX_per_attempt':sum(r.get('dtx_delta',0)for r in intervals)/(d['new_pdsch']+d['retx_pdsch']),
                'dtx_delta':sum(r.get('dtx_delta',0)for r in intervals),
                'harq_abort_delta':sum(r.get('error_delta',0)for r in intervals),
                'pending_median':statistics.median(r['pending_cached_bytes']for r in intervals),
                'pending_zero_samples':sum(r['pending_cached_bytes']==0 for r in intervals),
                'pucch_success_SNR_median':statistics.median(snr)}
    result={'case':case,'active':aggregate(active),
            'steady_after_first5s':aggregate([r for r in active if r['from_absolute_frame']>=start+500]),
            'joined_intervals':parsed['intervals']}
    ue=(Path('private_snapshots/recent')/case/'ue/radio.log').read_text(encoding='utf-8',errors='replace')
    result['ue_visible_counts']={key:ue.count(key)for key in [
        'before DLSCH decoding completed','received all 0 pdu','nr_ue_pdsch_procedures failed',
        'nrLDPC_coding_decoder returned an error','nr_segmentation.c: too many segments']}
    result['limitations']=['Active RLC PDU rate>5Mbps; steady excludesfirst5s, notexactclock-croppedTCPwindow.',
                          'HARQretry is notdirectUECRCfailure; visiblelogs lackdenominators andmaybe suppressed.',
                          'SuccessfulPUCCH SNR doesnotcharacterizeDTX attempts.',
                          'Crosscasesareassociations; olderhardwarestateunconfirmed.']
    Path('audit_phy_feedback',case+'-steady-mac.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('cases',nargs='+');a=p.parse_args()
    for case in a.cases:
        r=analyze(case)
        print(json.dumps({k:v for k,v in r.items()if k not in ['joined_intervals','limitations']}))
