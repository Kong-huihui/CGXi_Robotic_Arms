"""Local-only state audit and mathematical candidate; no SSH/build/RF."""
from pathlib import Path
import hashlib
import json
import math
import difflib
import re

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / 'resync_phy_state'
SOURCE = ROOT / 'audit_resync_20261114/timing/candidate/executables/nr-ue.c'
BASE_SHA = '90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461'
ENV = 'DPDKRF_RESYNC_FO_INTEGRATOR_RESET'

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    OUT.mkdir(exist_ok=True)
    assert digest(SOURCE) == BASE_SHA
    source = SOURCE.read_text(encoding='utf-8')
    old = '''    if (get_nrUE_params()->cont_fo_comp) {
      UE->freq_offset = freq_offset - UE->dl_Doppler_shift;
    } else {
'''
    new = '''    /* Optional reacquisition experiment. The new coarse estimate is
     * assigned to freq_offset below. freq_off_acc is a sum of
     * residual-Hz observations, not the absolute coarse frequency. Clear only
     * that residual integrator after a successful fresh acquisition; failed
     * searches and the default path retain their original behavior. Normal
     * DL/UL actors were flushed before entering the sync actor. */
    const char *reset_fo_integrator = getenv("DPDKRF_RESYNC_FO_INTEGRATOR_RESET");
    if (reset_fo_integrator) {
      AssertFatal(strcmp(reset_fo_integrator, "1") == 0
                      && get_nrUE_params()->cont_fo_comp == 1 && UE->sl_mode == 0
                      && UE->dl_Doppler_shift == 0 && UE->ul_Doppler_shift == 0,
                  "FO integrator reset requires terrestrial software FO1 and value 1\\n");
    }
    if (get_nrUE_params()->cont_fo_comp) {
      UE->freq_offset = freq_offset - UE->dl_Doppler_shift;
      if (reset_fo_integrator) {
        const double previous_acc = UE->freq_off_acc;
        UE->freq_off_acc = 0.0;
        LOG_I(PHY,
              "UE_FO_REACQUIRE_RESET coarse_hz=%d compensated_hz=%.17g "
              "previous_residual_sum=%.17g residual_sum=0\\n",
              freq_offset, UE->freq_offset, previous_acc);
      }
    } else {
'''
    assert source.count(old) == 1
    candidate = source.replace(old, new)
    assert candidate.replace(new, old) == source
    patch = ''.join(difflib.unified_diff(source.splitlines(True), candidate.splitlines(True),
                                       fromfile='a/executables/nr-ue.c', tofile='b/executables/nr-ue.c'))
    (OUT / 'reset-residual-integrator.patch').write_text(patch, encoding='utf-8', newline='\n')
    # Executable model of precisely the equations in the cached current source.
    def reacquire(coarse, previous_acc, enabled, success=True):
        if not success:
            return None, previous_acc
        return float(coarse), 0.0 if enabled else previous_acc
    def update(f, acc, residual, p=.01, i=.001, pbch_ok=True):
        return (f + p*residual + i*acc, acc + residual) if pbch_ok else (f, acc)
    checks = []
    for coarse in [-900, -400, 0, 400, 900]:
        for acc in [-100000., -10000., 0., 10000., 100000.]:
            f, a = reacquire(coarse, acc, False)
            assert f == coarse and a == acc
            f, a = reacquire(coarse, acc, True)
            assert f == coarse and a == 0
            assert update(f, a, 0) == (float(coarse), 0.)
            assert update(f, a, 100, pbch_ok=False) == (float(coarse), 0.)
            assert reacquire(coarse, acc, True, False) == (None, acc)
            checks.append({'coarse_hz': coarse, 'old_residual_sum': acc, 'passed': True})
    # e=F-Ftrue, residual=-e. A_stale alone injects an unneeded transient.
    model = []
    for initial_acc in [1000., 10000., 100000.]:
        f = -400.; acc = initial_acc; errors = []
        for n in range(2500):
            f, acc = update(f, acc, -400.-f)
            errors.append(f+400.)
        model.append({'old_residual_sum': initial_acc,
                      'first_injected_hz': errors[0],
                      'maximum_absolute_error_hz': max(map(abs, errors)),
                      'error_at_20s_hz_assuming_50_updates_per_second': errors[999],
                      'error_at_50s_hz_assuming_50_updates_per_second': errors[-1]})
    # Exact linear state matrix [[1-P,I],[-1,1]], eigenvalue magnitude.
    p=.01; i=.001
    radius=math.sqrt(1-p+i)
    models = {'status':'PASS', 'state_fixtures': checks, 'count':len(checks),
              'linear_model':model, 'P':p,'I':i,'eigenvalue_magnitude':radius,
              'one_percent_envelope_updates':math.log(.01)/math.log(radius),
              'assumed_update_rate_hz':50,
              'limits':'Python equation/transform model only; not compiled C, full PHY, quantized FO compensation, an RF test, or measured integrator state. PBCH success gates real updates.'}
    (OUT / 'model-tests.json').write_text(json.dumps(models, indent=2)+'\n', encoding='utf-8')
    paths = [SOURCE,
      ROOT/'audit_resync_20261114/timing/source/ue/openair1/SCHED_NR_UE/phy_procedures_nr_ue.c',
      ROOT/'audit_phy_feedback/vendor_ue/openair1/SCHED_NR_UE/phy_procedures_nr_ue.c',
      ROOT/'audit_resync_20261114/timing/source/vendor_ue/executables/nr-ue.c',
      ROOT/'audit_resync_20261114/timing/source/ue/openair1/PHY/defs_nr_UE.h',
      ROOT/'audit_timing/cfo_runtime_review/source/openair1/PHY/NR_UE_TRANSPORT/nr_pbch.c',
      ROOT/'audit_timing/slot0_boundary_review/tracking_source/gnb/nr_adjust_synch_ue.c',
      ROOT/'audit_resync_20261114/timing/sync_private_iq/nr_initial_sync.c',
      ROOT/'audit_resync_20261114/timing/fo_continuous/baseline/openair1/PHY/nr_phy_common/src/nr_phy_common.c',
      ROOT/'audit_validity_20261114/source/prach_capture_baseline/adapter/dpdkrf_oai.c',
      ROOT/'audit_resync_20261114/timing/source/ue/openair2/LAYER2/NR_MAC_UE/main_ue_nr.c',
      ROOT/'audit_resync_20261114/timing/source/ue/openair2/LAYER2/NR_MAC_UE/config_ue.c',
      ROOT/'audit_validity_20261114/source/prach_amplitude/gnb/openair1/PHY/NR_UE_ESTIMATION/nr_ue_measurements.c',
      ROOT/'audit_timing/ue/ran/executables/nr-uesoftmodem.h',
      ROOT/'audit_resync_20261114/timing/prach_linear_amp/built-manifest.json',
      ROOT/'audit_resync_20261114/timing/fo_continuous/build-inventory.json',
      ROOT/'private_snapshots/recent/long201/ue/radio.log',
      ROOT/'private_snapshots/recent/long201/ue/manifest.json',
      ROOT/'audit_vendor_rf/amplitude_headroom_current.json']
    log=(ROOT/'private_snapshots/recent/long201/ue/radio.log').read_text(encoding='utf-8', errors='replace')
    sync_events=[{'line':j+1,'carrier_offset_hz':int(m.group(1))} for j,line in enumerate(log.splitlines())
                 if (m:=re.search(r'Got synch: hw_slot_offset \d+, carrier off (-?\d+) Hz',line))]
    timing_events=[{'line':j+1,'max_pos_acc':int(m.group(1)),'shift_for_next_frame':int(m.group(2))}
                   for j,line in enumerate(log.splitlines()) if (m:=re.search(r'max_pos_acc = (-?\d+), shiftForNextFrame = (-?\d+)',line))]
    receipt = {'scope':'local-only cached source/state audit; no SSH/RF/build/install',
      'production_main_sha256':'465b03211cd612307e9a77dcd2ba30d5cadf1b5c662ba47b2d21ca8b79b7d32a',
      'source_sha256':BASE_SHA,
      'sources':{str(x.relative_to(ROOT)).replace('\\','/'):digest(x) for x in paths},
      'candidate':{'default':'OFF (environment absent)', 'environment':ENV+'=1',
         'scope':'Only freq_off_acc=0 following successful coarse frequency assignment; no time, power, gain, TA, RRC, CRC/HARQ, packet or RF-register change.',
         'compiled':False,'installed':False,'runtime_gate_implemented':False,
         'source_after_sha256':hashlib.sha256(candidate.encode()).hexdigest(),
         'patch_sha256':digest(OUT/'reset-residual-integrator.patch'),
         'default_equivalence':'Exact patch removal returns original text; runtime absent flag preserves assignments. Not a byte-identical binary claim.',
         'deployment_constraint':'Existing exact-main/source registries would reject it; do not install without separate sealed build, rollback and registry/live gate work.'},
      'equations':{'measurement':'residual r in Hz from phase/(2*pi*two_OFDM_symbol_seconds)',
         'next_frequency':'F[n+1]=F[n]+P*r[n]+I*A[n]',
         'next_accumulator':'A[n+1]=A[n]+r[n]',
         'accumulator_units':'Hz summed over successful PBCH update events; not the coarse absolute CFO.',
         'reacquisition':'F=newCoarse-dlDoppler; existing A remains unchanged',
         'correct_neutral_reset':'A=0, not A=newCoarse and not A=newCoarse/I. The coarse estimate remains in F.',
         'defaults':'P=.01,I=.001 in cached own/vendor headers; manifests do not override. Not direct runtime reading of coefficient variables.'},
      'findings':[
        {'state':'freq_offset / common_vars.freq_offset','status':'refreshed_on_success','evidence':'nr_initial_sync.c:494 replaces common coarse estimate; nr-ue.c:219 assigns the compensated F. Failed searches do not resume normal traffic.'},
        {'state':'freq_off_acc','status':'retained_across_reacquisition','evidence':'phy_procedures_nr_ue.c:1066-1067 adds old integrator then sums new residual; cached sync/reset paths never reset it. Supplier cached PI uses same equation and its nr-ue reset omits this too. Current FO1 activates it; original native default FO0 does not.',
         'limit':'No actual A value collected. Shared state-retention candidate, not proof of a bug or observed 202 performance cause. Ideal constant-frequency loop is stable and forgets old A over successful updates; one-hour persistent degradation needs more than this transient argument. With real frequency drift, A can encode useful tracking slope; clearing it also discards that learned slope. This is an isolated experiment, not a claimed universally correct standard-mandated reset.'},
        {'state':'max_pos_acc / max_pos_iir','status':'retained','evidence':'time acc initialized once at UE_thread start; current resync reuses it; timing mirror uses sum(max_pos) plus Q15 IIR. Default time-I0 means acc does not change applied shift. IIR does affect proportional correction but forgets state rapidly.',
         'binding_limit':'Timing adjustment source is gNB mirror a4e6..., not independently current-UE-source-bound. Current465b unchanged object52ced16... is sealed in build evidence; require exact source/object verification before any timing change.'},
        {'state':'rx/tx frame alignment and work queues','status':'explicitly_refreshed','evidence':'fresh sync rx_offset/symbol/frame; syncInFrame; reorder_clear_context; current timing_advance=0; tx_wait array and dynamic barriers reset; old DL/UL actors flushed before search; clean_UE_harq. Local timing_advance previous value is consumed once then reconciled in first active write; not cumulative normal behavior.'},
        {'state':'rotation phase','status':'no persistent phase accumulator in function','evidence':'nr_fo_compensation recreates rot[128] from caller sample_offset each call. Existing quantization/deadzone and UL int32 timestamp conversion remain numerical limitations but are not stale per-recovery phase storage.'},
        {'state':'RX digital gain / private sync gain','status':'fixed, not compounded','evidence':'adapter caches RX_SHIFT=1, multiplies fresh raw samples by2; no headroom/post-tune flag in profile. Sync allocates new buffer/copies fresh raw frame then x2 each attempt. Diagnostic counters only limit logs. Flags cannot accumulate another multiplication across recoveries.'},
        {'state':'PHY received-power averages','status':'retained exponentially filtered state','evidence':'init_averaging set once during signal init; measurement average uses .5old+.5new. Old contribution is 1/1024 after10 fresh measurements; not evidence of sustained gain loss. AGC disabled and driver analog gain callback stub.'},
        {'state':'MAC SSB/CSI power and time alignment','status':'cleared by reestablishment/fallback configuration release','evidence':'release_mac_configuration resets ssb_measurements,csirs_measurements,ul_time_alignment; normal measurement indication overwrites SSB fields. Release uses zero while cold init uses INT_MIN: possible first-measurement sentinel inconsistency, no measured persistent bug. Fixed PRACH128 makes generated amplitude independent of this dBm value.'}
      ],
      'long201_observations':{'synchronization':sync_events,'timing_state':timing_events,
        'meaning':'Real successful same-PID reacquisition retains timing accumulator, but observed applied drift is zero. No freq_off_acc INFO log exists. Last post-stop search attempts are not extra successful recovery.'},
      'next_falsification':[
        'First finish cold-process vs recovered-process TCP comparison under same exact radio settings; do not infer causality from 202 recovery-rate trend without initial baseline.',
        'If testing candidate, use one sealed binary with OFF/ON environment controls; preserve same initial acquisition and three outages, record old A/new coarse at each successful sync and first successful PBCH updates sparsely, not verbose PHY debug.',
        'Separate cold-state estimator reset experiment from already prepared phase-vector numerical candidate. Do not combine FO reset, RX gain, MCS cap, congestion control or burst changes.',
        'Failure/discarded-sync, FO0/2/3, sidelink and NTN are outside enabled prototype scope; retain original default behavior and reject unsupported enabled configuration.'
      ]}
    (OUT/'audit.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'report':str(OUT/'audit.json'),'report_sha256':digest(OUT/'audit.json'),
                      'patch_sha256':digest(OUT/'reset-residual-integrator.patch'),
                      'model_cases':len(checks),'remote_actions':False}))

if __name__=='__main__':
    main()
