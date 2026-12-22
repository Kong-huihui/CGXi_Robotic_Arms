"""Independent local scalar model and source review; no SSH, RF, or edits to candidate."""
from pathlib import Path
import hashlib, json, math
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CAND = ROOT / 'audit_resync_20261114/phy/fo_continuous'
FS = 122880000
Q = 16384
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def i32(n): return (int(n) + 2**31) % 2**32 - 2**31
def lut(phase):
    quarter = np.floor(np.sin(np.arange(129) * math.pi / 256) * Q + .5).astype(np.int64)
    table = np.r_[quarter[:128], quarter[128:0:-1], -quarter[:128], -quarter[128:0:-1]]
    phase = np.asarray(phase)
    index = np.floor(np.abs(phase) * 512 + .5).astype(np.int64) % 512
    index = np.where(phase < 0, -index, index) % 512
    return np.stack([table[(index + 128) % 512], table[index]], axis=-1)
def cmul(a,b, saturate=False):
    r=(a[...,0]*b[...,0]-a[...,1]*b[...,1]) >> 14
    i=(a[...,0]*b[...,1]+a[...,1]*b[...,0]) >> 14
    out=np.stack([r,i],axis=-1)
    return np.clip(out,-32768,32767) if saturate else (out+32768)%65536-32768
def oscillator(fo, offset, size):
    inc=-fo/FS; phase=int(offset)*inc; phase-=int(phase)
    base=lut(phase + np.arange(128)*inc)
    out=[]; block=0.; remaining=size
    while remaining > 128:
        out.append(base.copy() if not out else cmul(base,lut(block),True))
        remaining-=128;block+=128*inc;block-=int(block)
    out.append(base[:remaining] if not out[:-1] and not block else cmul(base[:remaining],lut(block),True))
    return np.concatenate(out)
def angle(x): return np.arctan2(x[...,1],x[...,0])
def circular(x): return (x+math.pi)%(2*math.pi)-math.pi

def main():
    counts=0; maxerr=0.; maxjoin=0.; maxmag=0.
    for fo in [-4000.,-937.501,-937.5,-937.499,-534.,-513.,0.,513.,937.5,4000.]:
      for off in [-2**31,-1228799,0,1228799,2**31-1]:
        for n in [0,1,7,127,128,129,4096,61440]:
          z=oscillator(fo,off,n); assert len(z)==n
          if n:
            inc=-fo/FS; p=off*inc;p-=int(p)
            err=np.abs(circular(angle(z)-2*math.pi*(p+np.arange(n)*inc)))
            maxerr=max(maxerr,float(err.max()))
            maxmag=max(maxmag,float(np.abs(np.linalg.norm(z,axis=1)/Q-1).max()))
            assert err.max()<.0127
          if n>128:
            for cut in [7,128,n-1]:
              # Same mathematical absolute anchor, no int32 rollover.
              if off+cut <= 2**31-1:
                joined=np.r_[oscillator(fo,off,cut),oscillator(fo,off+cut,n-cut)]
                maxjoin=max(maxjoin,float(np.abs(circular(angle(joined)-angle(z))).max()))
          counts+=1
    raw=np.array([[30000,30000]],dtype=np.int64)
    rotor=lut(.125)
    wide=np.array([(30000*int(rotor[0])-30000*int(rotor[1]))>>14,
                   (30000*int(rotor[1])+30000*int(rotor[0]))>>14])
    wrapped=cmul(raw,rotor)[0]
    assert wide[1]>32767 and wrapped[1]<0
    # Phase jumps inherited from narrowing the UL timestamp to signed int.
    fo=-513.; boundary=2**31; prev=boundary-1
    jump=circular(2*math.pi*((i32(boundary)-i32(prev)-1)*(-fo/FS)))
    paths=[CAND/'fo-phase-continuous.patch', CAND/'oai_fo_phase_continuous.h',
      CAND/'private/preview/openair1/PHY/nr_phy_common/src/nr_phy_common.c',
      ROOT/'audit_resync_20261114/timing/candidate/executables/nr-ue.c',
      ROOT/'audit_resync_20261114/phy/sync_replay/private/headers/openair1/PHY/MODULATION/slot_fep_nr.c',
      ROOT/'audit_resync_20261114/phy/sync_replay/private/headers/openair1/PHY/TOOLS/tools_defs.h']
    out={'schema':1,'verdict':'no blocking finding for isolated default-OFF candidate and controlled low-amplitude current profile',
      'files':{str(p.relative_to(ROOT)):sha(p) for p in paths},
      'independent_scalar_model':{'cases':counts,'max_phase_error_radians':maxerr,
       'max_magnitude_relative_error':maxmag,'max_partition_phase_difference_radians':maxjoin,
       'inherited_high_amplitude_example':{'input':raw[0].tolist(),'rotor_q14':rotor.tolist(),'wide_result':wide.tolist(),'int16_result':wrapped.tolist()},
       'inherited_int32_timestamp_rollover':{'period_seconds':2**32/FS,'first_signed_boundary_seconds':2**31/FS,'extra_phase_jump_at_minus513_hz_radians':float(jump)},
       'scope':'Independent scalar/LUT model only, not a replacement for actual compiled SIMD/ASAN fixture or RF validation.'},
      'review':[
       'Scope is exactly nr_fo_compensation: input CFO, PI estimator, timestamps, gain settings, CRC/HARQ and initial-sync separate oscillator are not edited.',
       'DL nr_slot_fep calls once per FFT/antenna with rx_offset within its frame/ring; retains per-symbol anchor and existing frame wrap conventions. Legacy dead-zone is not loss of all inter-symbol CPE correction.',
       'UL write uses signed-int sample_offset after implicit uint64 timestamp narrowing. Existing int32 wrap and changes to CFO between calls can still cause phase discontinuity. Candidate is continuous within each call up to LUT error, not globally phase continuous.',
       'First 128 coefficients identical; subsequent blocks derive from immutable base and separately quantized cumulative phase. Bounded approximately two LUT half-step errors replace accumulating quantized slope error. Two LUT approximations need not be bit-identical to a direct per-sample LUT.',
       'Both rotation inputs are Q14 unit-magnitude coefficients. Their int32 sums remain safe, and intermediate rotate saturation cannot approach int16 rails in this domain. Added stack is 512 bytes per call.',
       'Final existing mult_complex_vectors has int16 truncation/wrap, not saturation. Any rotated input magnitude above int16 component range may wrap. Current captured low-amplitude IQ does not approach this condition; no general no-clipping guarantee.',
       'CHUNK 128 is divisible by SIMD widths, original final size path handles 0, 1..127 and exact multiples. Exact in-place input/output is retained; arbitrary partially overlapping buffers are not promised.',
       'At current 122880 samples/ms and finite CFO in tested range ±4000 Hz, samples_per_ms*1000 and double-to-int phase reductions stay in range. Nonfinite/extreme CFO, invalid size and enormous sample-rate arguments remain outside validated caller contract, as before.',
       'Atomic cached env permits unset/empty/0 OFF and explicit 1 ON, one initialization message per translation unit. Concurrent first calls do not mutate oscillator state, which is stack local. Default output equivalence demonstrated in actual-code fixtures; exact performance/binary equivalence is not claimed.',
       'Existing actual compiled fixture covers 1140 combinations in OFF/ON and ASAN/UBSAN, in-place equality, output sentinels. Benchmark shows modest additional cost, approximately 0.28us/FFT and 5.22us/slot on idle supplier CPU; not a loaded ownUE deadline guarantee.',
       'Long170 and amp197 initial CFO estimates both occupy the same legacy quantization region; this defect alone does not establish the cause of their throughput difference. Business-time PI CFO is not recorded. Offline waveform RMS error is not measured RF EVM or decoder success.'
      ],'production_modified':False,'RF_started':False,'SSH_opened':False}
    target=Path(__file__).with_name('fo-continuous-independent-review.json')
    target.write_text(json.dumps(out,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'output':str(target),'model':out['independent_scalar_model'],'verdict':out['verdict']},indent=2))
if __name__=='__main__':main()
