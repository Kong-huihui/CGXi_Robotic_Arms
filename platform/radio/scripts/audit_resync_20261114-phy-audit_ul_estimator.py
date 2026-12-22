"""Bounded local source/metadata audit; no production edits or RF."""
import collections, hashlib, json, math, re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent

def segment(tbbytes):
    A=tbbytes*8; B=A+(24 if A>3824 else 16)
    C=math.ceil(B/(3840-24)) if B>3840 else 1
    kp=(B+(24*C if C>1 else 0))//C
    kb=10 if B>640 else 9 if B>560 else 8 if B>192 else 6
    z0=math.ceil(kp/kb)
    step=1 if z0<=16 else 2 if z0<=32 else 4 if z0<=64 else 8 if z0<=128 else 16 if z0<=256 else 32
    z=math.ceil(z0/step)*step;K=10*z
    return dict(tb_bytes=tbbytes,A=A,B=B,BG=2,C=C,Kprime=kp,Z=z,K=K,F=K-kp)

def main():
    sources={
      'current_estimator':'private_snapshots/ul_receiver_source_20261116/openair1/PHY/NR_ESTIMATION/nr_ul_channel_estimation.c',
      'current_demod':'private_snapshots/ul_receiver_source_20261116/openair1/PHY/NR_TRANSPORT/nr_ulsch_demodulation.c',
      'current_dmrs':'private_snapshots/ul_receiver_source_20261116/openair1/PHY/NR_REFSIG/dmrs_nr.c',
      'current_decoder':'private_snapshots/ul_receiver_source_20261116/openair1/PHY/NR_TRANSPORT/nr_ulsch_decoding.c',
      'cached_phy_indication':'audit_phy_feedback/gnb/openair1/SCHED_NR/phy_procedures_nr_gNB.c',
      'cached_power_control':'audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_primitives.c',
      'cached_common_helper':'audit_resync_20261114/timing/fo_continuous/baseline/openair1/PHY/nr_phy_common/src/nr_phy_common.c',
      'cached_SIMD_header':'audit_resync_20261114/phy/llr_replay/own_snapshot/ran/openair1/PHY/sse_intrin.h',
      'cached_segmentation':'audit_resync_20261114/phy/llr_replay/nr_segmentation.c',
    }
    cqi={}
    for case in ['ulphase219','left220']:
        p=ROOT/'private_snapshots/recent'/case/'gnb/radio.log'
        rows=[dict(re.findall(r'(\w+)=([\w-]+)',l)) for l in p.read_text(errors='replace').splitlines() if l.startswith('OAI_UL_OUTCOME_SAMPLE ')]
        cqi[case]={k:dict(sorted(collections.Counter(int(r['cqi']) for r in rows if r['kind']==k).items())) for k in ['fail','success_phase']}
    allocations=[]
    for start,n in [(0,135),(139,134),(12,123)]:
        k0=(2458+12*start)%4096
        allocations.append(dict(rb_start=start,rb_size=n,first_fft_bin=k0,last_fft_bin=(k0+12*n-1)%4096,
                                dmrs_REs=6*n,local_channel_complex_count=12*n))
    phases={}
    for f in [442,502,600,937.5]:
        phases[str(f)]={'max_four_symbol_phase_degrees_approx':360*f*4*(0.0005/14)}
    r={
      'scope':'Local source/metadata audit. No new RF, SSH, capture, or production edits.',
      'actual_sample_CQI_histograms':cqi,
      'CQI_meaning':{'formula':'OAI PHY SNRtimes10=dB(power_tot)-dB(noise_tot); cqi=floor((640+SNRtimes10)/5). Interior cqi encodes SNR in [0.5*cqi-64, 0.5*cqi-63.5) dB.',
                    'source':'cached_phy_indication:456-472; this is implementation power/noise estimation, not EVM or a 3GPP-certified channel-quality measurement',
                    '219_failure_sample_range_db':[8,9.5], '220_non_DTX_failure_sample_range_db':[15,17.5],
                    'MAC_periodic_SNR':'nr_mac_get_snr returns avg_snr+tpc_in_flight; raw measurement EMA0.975 and scheduled txpower correction precede this. Do not identify periodic29dB with failed-TB actual SNR.'},
      'frequency_index_review':{'allocations':allocations,
        'result':'Type1 linear estimator samples absolute FFT(k0+4*n+2*kline+delta)%4096 and writes local contiguous channel coefficients. No observed128RB/nonzero-start truncation in this source path.',
        'pilot_generation':'nr_pusch_dmrs_rx receives (bwp_start+rb_start)*12; relative output pilot[0..6N-1]. Peer is separately reviewing transmitter/gold alignment.',
        'max_ch':'Overwritten at each pilot, but only multi-layer shift uses max_ch; SISO shift_ch_ext is0, so this does not explain current case.'},
      'time_estimation':{'default':'chest_time0 selects the last preceding DMRS; if none, next available. Formask1057 symbols0/5/10, max age4symbols; no time interpolation or residual phase tracking in this path.',
        'residual_CFO_conditional_phase':phases,
        'limits':'Startup DL CFO is not a measured steady UL residual. Pure500Hz over4symbols is~25.7deg; cannot assert it causes all failedQPSK or rule out ICI/channel drift.',
        'time_avg1_caution':'Existing averaging sums int16 channels with saturation before division. Three equal components above10922 can saturate; frequency offset can also cancel averaged phasors. Do not assume timeavg1 is an unqualified improvement.'},
      'existing_receiver_probe':{'native_option':'gNB --chest-freq1, keep --chest-time0/default0',
        'effect':'Type1 averages six pilots within eachPRB with NO_INTERP1, bypassing frequency interpolation and estimated-delay compensation; preserves RF, TB bits and CRC.',
        'readiness':'Common parser exists default0; nr-gnb copies to gNB->chest_freq. Root launcher currently exposes UE-only chest flag; explicit gNBargv/identity binding still needed.',
        'scope_risks':'Avg code separately handles first/lastPRB and is invalid forN1; current MAC minimum5 and Msg3minimum8 avoid this known edge. SISO ignores MMSE nvar, which is not populated by this average branch.'},
      'Hnorm32_conditional':{'source_status':'Current receiver calls nr_channel_level; arithmetic reviewed in cached common/SIMD source, not newly read gNB binary proof.',
        'mechanism':'AVX2 average accumulates shifted squared-complex norms in32-bit lanes, then widens. With firstDMRS810RE padded816, factor2=4, eachlane102 additions, signed accumulation can exceed2^31 at uniform complex magnitude about18354.',
        'interpretation':'Arithmetic capacity warning only. No current UL channel-coefficient IQ captured, so this is not evidence of actual overflow and does not justify a blind gain/LLR change.'},
      'low_TBS_BG2_conditional':[segment(n) for n in [545,881,801]],
      'low_TBS_notes':['MCS table1QPSK changes target rate120/1024 to193/1024 from0to1, a~61% rate increase.',
                       'Observed545/881/801byte examples are allBG2/C2 under standardR<=0.25 selection, butZ changes224/384/352.',
                       'No actualUL CB LLR/iteration metadata captured; shared decoder return>=max is rejected as before, cannot identify iteration-edge cause fromMAC CRC alone.',
                       'These dimensions do not identify the previously studiedC6tail case, and realDL LLR tests cannot be generalized to these UL inputs.'],
      'source_sha256':{k:{'path':p,'sha256':hashlib.sha256((ROOT/p).read_bytes()).hexdigest()} for k,p in sources.items()}}
    out=HERE/'ul-estimator-source-review.json';out.write_text(json.dumps(r,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'path':str(out),'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'segmentation':r['low_TBS_BG2_conditional']}))

if __name__=='__main__':main()
