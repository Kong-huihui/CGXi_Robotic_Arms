"""Local source/provenance review of iqpre180. No network/control/RF calls."""
from pathlib import Path
import collections
import hashlib
import json
import re
import struct

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
CAP=ROOT/'private_snapshots/iq_current/iqpre180'
OLD=ROOT/'private_snapshots/recent/long170'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    capture=json.loads((CAP/'ue/capture.json').read_text())
    current=json.loads((CAP/'gnb/manifest.json').read_text())
    old={role:json.loads((OLD/role/'manifest.json').read_text()) for role in ('gnb','ue')}
    sources=['audit_validity_20261114/ue_iq_capture_current.c',
             'private_snapshots/iq_probe_current_inputs/source/dpdkrf_lib.c',
             'private_snapshots/iq_probe_current_inputs/source/dpdkrf_lib.h',
             'private_snapshots/iq_probe_current_inputs/source/OAI_IF/oai_if.c',
             'private_snapshots/iq_probe_current_inputs/source/vendor_rf_ue_rx_generation.h',
             'private_snapshots/iq_probe_current_inputs/source/drv_if.c',
             'audit_timing/coding_boundary_audit/gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_bch.c']
    data=[]
    for ch in (0,1):
        path=CAP/'ue'/('rx-channel-'+str(ch)+'.iq16')
        raw=path.read_bytes();pattern=raw[:4]
        constant=len(raw)%4==0 and raw==pattern*(len(raw)//4)
        assert constant
        data.append({'channel':ch,'samples':len(raw)//4,'sha256':digest(path),
                     'all_complex_samples_identical':constant,'single_complex_value_iq':list(struct.unpack('<hh',pattern)),
                     'exact_zero_ac_variance':True})
    first=capture['first_sample'];q=first//960;assert first%960==0
    counts=collections.Counter((q+i)%1280 for i in range(5120))
    assert len(counts)==1280 and set(counts.values())=={4}
    paths={Path(k).name:v for k,v in current['files'].items() if k.endswith(('.so','nr-softmodem'))}
    old_paths={Path(k).name:v for k,v in old['gnb']['files'].items() if k.endswith(('.so','nr-softmodem'))}
    assert paths==old_paths
    old_ue=(OLD/'ue/radio.log').read_text(encoding='utf-8',errors='replace')
    new_ue=(CAP/'ue/capture.log').read_text(encoding='utf-8',errors='replace')
    def startup(text):
        params=re.search(r'dpdk_device_start .*?ant tx (\d+), rx (\d+), dataRate (\d+), loopdelay (\d+), attl (\d+)',text)
        exchange=re.search(r'exchange Falg=(\d+); data: ([^\r\n]+)',text)
        ctl=re.search(r'DPDKRF_UE_CONTROL_STATE (\{[^\r\n]+\})',text)
        temperatures=re.search(r'ctrl_recv: temp=(\d+); (\d+),(\d+);',text)
        return {'device_start_parameters':list(map(int,params.groups())),
                'exchange_flag':int(exchange[1]),'first_wire_header_words':exchange[2],
                'control_observed':json.loads(ctl[1])['observed'],
                'temperatures_zynq_9371a_9371b':list(map(int,temperatures.groups())),
                'rx_coefficients_first':re.search(r'rx: coef: ([^\r\n]+)',text)[1],
                'pa_lna_first':re.search(r'pa=(\d+);lna=(\d+)',text).groups()}
    old_start=startup(old_ue);new_start=startup(new_ue)
    equal_keys=['device_start_parameters','exchange_flag','first_wire_header_words','control_observed','rx_coefficients_first','pa_lna_first']
    report={
        'scope':'Independent local source and recorded-data review only. No SSH, controls, RF starts or deployment.',
        'sources':[{'path':p,'sha256':digest(ROOT/p)} for p in sources],
        'data':data,'capture_categories':capture['categories'],
        'ring_coverage':{'first_sample':first,'first_absolute_packet':q,'packet_counter_bits':q.bit_length(),
                         'sample_counter_bits':first.bit_length(),'ring_slots_visited':len(counts),
                         'visits_per_slot':4,'assertion':'Each entire960-sample ring packet copied four times with matching fresh generation labels; not a single fixed-offset sample.'},
        'gnb_runtime_hashes_unchanged_from_long170':paths,
        'startup':{'long170':old_start,'iqpre180':new_start,
                   'matching_fields':{key:old_start[key]==new_start[key] for key in equal_keys}},
        'host_path_findings':[
            'Current lower60ec is shared by long170 and probe. dpdk_device_start(TX1,RX1,rate1,attl0) maps logical bank0 to gDpdkBufRx rows0/1; RX>2 alone enables rows2/3. Both runs choose exchangeFlag0 and matching first port header, so the probe did not switch the known working logical/physical bank.',
            'SISO still receives both960-complex-sample wire payload lanes. dpdkrf_lib.c173-182 computes nn=(uint64_t q%1280)*960 and memcpy copies both lanes before the generation end publication. There is no SISO RX fill or zeroing in this path.',
            'RX-generation begin/end update only independent atomic version/q labels. They contain no writes to RX IQ. The probe ringcopy uses (uint64_t q*960)%1228800; current11.13e12 sample timestamp fits64bit. Multiplication and modulo remain correct after2^43; each offset narrows only after modulo.',
            'Initialization zeroes RX/TX arrays and capture outputs. Observed nonzero words(2,25) and(-11,-6) cannot be untouched zero initialization. Fresh tags establish host-ring provenance but do not certify payload RF content or independent wire header validity.',
            'Probe bypasses OAI main, PBCH decoder, digital RX shift, software CFO compensation, and trx_dpdkrf_read timestamp/read-offset state. Those UE upper paths therefore cannot create this saved constant waveform.',
            'Probe disables paired TX layout and never performs an upper TX write; the lower sends zeroed TX ring contents. That choice changes only the UE transmit path, not RX pointer mapping. Zero-return packets do not prove RF TX/LO leakage off.',
            'gNB main/adapter/lower hashes, SISO mode both, TX1/RX1, rate1, packetlead64, TX_AMP1642 and RF attenuation0 match successful long170. The diagnostic reduces resources273->217 while preserving122.88Msps/FFT4096/CP288,352 and actualSSB FFT index3946. This is a resource/configuration difference, not exact whole-waveform equivalence.',
            'Cached schedule_nr_mib schedules the configured SSB by frame/slot/bitmap independently of connected UE presence; a silent UE is not a reason for all broadcast IQ to be absent. MAC frame advancement/positive software TX copy lead are not direct proof of nonzero emitted gNB RF.'
        ],
        'board_state_candidate':{
            'observation':'UE9371 temperatures changed from57/58C in long170 to35/33C in iqpre180 after the long RF-off interval; digital gains/coefficients/LO/trigger reported unchanged.',
            'source':'UE dpdkrf_lib.h43-45 defines debugMode51 normal/71 stop/81 restart and radioKeepAlive as RF lifetime after fiber stops. drv_if.c211 setCtrlMsg(NULL) zeroes a request; current normal startup does not explicitly write debugMode51 or refresh radioKeepAlive.',
            'hypothesis':'A prior RF sleep/stop state surviving transport restart could produce valid changing packet counters but fixed receiver samples. This is a hypothesis to test with fullGET/known documented state commands, not proof of AD9371 power-down.',
            'limits':'Control ACK equality covers configured LO/rate/gain/trigger, not ADC activity, RF PLL lock or valid IQ. Temperature may have other causes. Do not infer a particular register value or issue speculative control writes.'},
        'discriminators':[
            'Independent bounded raw-mbuf callback capture before ring memcpy can confirm whether the identical two lane values already arrive on the wire; PHY agent owns this work.',
            'If raw wire is constant too, compare UE ambient/no-gNB versus gNB-on under identical verified state. Constant ambient as well would favor UE receive-path freeze/clamp over only missing gNB broadcast, but requires measured evidence.',
            'Separately observe nonzero gNB bank0 TX packet payload/SSB before NIC emission if needed; it proves host digital generation, not actual RF emission. No such current capture is available.',
            'Read complete existing board control state including radioKeepAlive/debugMode and compare actual post-restart data/counters if root authorizes restart. Restart recovery alone does not distinguish counter width from RF sleep/PLL state.'
        ],
        'conclusion':'No observed SISO lane remapping, RX-generation fill, host read-offset or2^43 arithmetic mechanism explains constant IQ. Independent pre-ring packet payload verification is the next decisive boundary. Current evidence does not yet distinguish absent gNB RF from frozen/clamped UE receive data.'}
    target=HERE/'iqpre180-constant-path-review.json'
    target.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps({'path':str(target),'data':data,'ring_coverage':report['ring_coverage'],'startup_matching':report['startup']['matching_fields']},indent=2))


if __name__=='__main__':main()
