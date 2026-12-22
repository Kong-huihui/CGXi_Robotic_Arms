"""Compare an online search window with a CRC-positive archive and an RF-off capture."""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from scipy.signal import fftconvolve, find_peaks

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / 'latency_review'))
from blind_acquisition import ACTIVE_BINS, FFT_SIZE, FRAME, SYMBOL_STRIDE, REFERENCES, sss, ACTIVE
from check_pbch import pbch_soft_values, decode, SAMPLE_RATE


def inspect(path):
    raw = np.fromfile(path, dtype='<i2', count=4 * FRAME)
    assert len(raw) == 4 * FRAME
    raw = raw.reshape(-1, 2)
    iq = raw[:, 0].astype(np.float32) + 1j * raw[:, 1].astype(np.float32)
    iq -= iq.mean(dtype=np.complex128)
    pss_kernel = REFERENCES[0][1]
    template = np.zeros(FFT_SIZE, np.complex64)
    template[ACTIVE_BINS] = sss(0, 0)[ACTIVE]
    sss_kernel = np.fft.ifft(template).astype(np.complex64)[::-1].conj()
    rms = float(np.sqrt(np.mean(abs(iq)**2, dtype=np.float64)))
    report = dict(complex_rms=rms, input_20ms_sha256=hashlib.sha256(raw.tobytes()).hexdigest(), offsets=[])
    usable = len(iq) - 3 * SYMBOL_STRIDE - FFT_SIZE + 1
    time_s = np.arange(len(iq), dtype=np.float64) / SAMPLE_RATE
    for hz in (0, -15000, 15000, -30000, 30000):
        stream = iq * np.exp(-2j * np.pi * hz * time_s).astype(np.complex64) if hz else iq
        primary = abs(fftconvolve(stream, pss_kernel, mode='valid')[:usable])**2
        secondary = abs(fftconvolve(stream[2*SYMBOL_STRIDE:], sss_kernel, mode='valid')[:usable])**2
        paired = primary * secondary
        peaks = find_peaks(paired, distance=128)[0]
        top = peaks[np.argsort(paired[peaks])[-8:]]
        pilots = []
        for sample in top:
            trials = [pbch_soft_values(stream, sample, 0, index) for index in range(8)]
            ibar = max(range(8), key=lambda i:trials[i][0])
            score, soft = trials[ibar]
            pilots.append((score, int(sample), ibar, soft))
        row = dict(offset_hz=hz, best_candidates=[])
        for score, sample, ibar, soft in sorted(pilots, key=lambda v:v[0], reverse=True)[:3]:
            row['best_candidates'].append(dict(sample=sample, ibar=ibar, pilot_score=float(score), **decode(soft, 0, ibar)))
        report['offsets'].append(row)
    return report


if __name__ == '__main__':
    paths = {case: WORK / 'private_snapshots/recent' / case / 'ue/rx_sync_iq.c16'
             for case in ('lat38_onlinebuf', 'lat56_onlinebuf')}
    background = 'lat32_post_background'
    paths[background] = WORK / 'private_snapshots/iq_current' / background / 'ue/rx-channel-0.iq16'
    result = {case:inspect(path) for case,path in paths.items()}
    for case, result_case in result.items():
        print(case, [(v['offset_hz'], [(r['pilot_score'], r['sfn_if_crc_pass']) for r in v['best_candidates'][:1]]) for v in result_case['offsets']], flush=True)
    assert any(c['sfn_if_crc_pass']==632 for o in result['lat38_onlinebuf']['offsets'] for c in o['best_candidates'])
    assert result[background]['complex_rms'] > 0 and not any(c['crc_pass'] for o in result[background]['offsets'] for c in o['best_candidates'])
    out = dict(method='Offline site-PCI 0 only, contiguous 20 ms with no wrapping; 5 frequency hypotheses, 8 paired PSS/SSS peaks each and the top 3 DMRS candidates decoded per offset. Negative control from the first 20 ms of a nonconstant recording with the owned gNB stopped. No effect on deployed receiver.', cases=result)
    (HERE / 'iq56-frequency.json').write_text(json.dumps(out, indent=2)+'\n', newline='\n')
