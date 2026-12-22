"""Offline CRC check at previously measured repeated PSS times, using py3gpp 0.6.0."""
import json
from pathlib import Path

import numpy as np
import py3gpp as nr

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FFT_SIZE = 4096
SAMPLE_RATE = 122880000
SYMBOL_STRIDE = 4384
SSB_BINS = (3946 + np.arange(240)) % FFT_SIZE


def pbch_soft_values(iq, sample, pci, ibar):
    pilots, symbols = map(np.array, nr.nrPBCHDMRSIndices(pci, 'python'))
    reference = nr.nrPBCHDMRS(pci, ibar)
    indices = nr.nrPBCHIndices(pci)
    soft = np.zeros(len(indices), complex)
    coherent, total = 0., 0.
    for symbol in (1, 2, 3):
        start = sample + symbol * SYMBOL_STRIDE
        grid = np.fft.fft(iq[start:start+FFT_SIZE])[SSB_BINS]
        groups = [(0, 48), (192, 240)] if symbol == 2 else [(0, 240)]
        for lo, hi in groups:
            pmask = (symbols == symbol) & (pilots >= lo) & (pilots < hi) & (SSB_BINS[pilots] != 0)
            x = pilots[pmask]
            channel = grid[x] * reference[pmask].conj()
            # Leave each pilot out of its own predictor when scoring its identity.
            kernel = np.ones(7)
            kernel[3] = 0
            smooth = np.convolve(channel, kernel, 'same') / np.convolve(np.ones(len(x)), kernel, 'same')
            coherent += np.vdot(smooth, channel).real
            total += np.vdot(channel, channel).real
            variance = np.mean(abs(smooth-channel)**2)
            dm = (indices//240 == symbol) & (indices%240 >= lo) & (indices%240 < hi)
            pos = indices[dm] % 240
            estimate = np.interp(pos, x, smooth)
            soft[dm] = grid[pos] * estimate.conj() / max(variance, 1e-12)
            soft[dm & (SSB_BINS[indices % 240] == 0)] = 0
    return coherent / total, soft


def decode(soft, pci, ibar):
    llr = np.column_stack((soft.real, soft.imag)).ravel()
    llr *= 1 - 2 * nr.nrPBCHPRBS(pci, ibar, len(llr)).astype(int)
    _, crc, payload, low_sfn, _, _ = nr.nrBCHDecode(llr, 8, 8, pci)
    sfn = int(''.join(map(str, np.r_[payload[1:7], low_sfn].astype(int))), 2)
    return {'crc_pass':int(np.asarray(crc).item()) == 0, 'sfn_if_crc_pass':sfn if not np.any(crc) else None}


def main():
    captures = [json.loads((HERE / name).read_bytes())['cases']
                for name in ('broadcast-comparison.json','broadcast-channel1.json')]
    cases = {}
    for pair in zip(*captures):
        name = pair[0]['case']
        assert name == pair[1]['case']
        if any(r.get('constant_input') for r in pair):
            cases[name] = {'skipped':'constant input'}
            continue
        iq = []
        for channel in (0, 1):
            raw = np.fromfile(ROOT / 'private_snapshots/iq_current' / name / 'ue' / f'rx-channel-{channel}.iq16', dtype='<i2')
            v = raw[::2].astype(np.float32) + 1j*raw[1::2].astype(np.float32)
            iq.append(v - v.mean(dtype=np.complex128))
        periods = []
        for period in (0, 1):
            pos = [round(r['nid2_zero_pair_ms'][period] * SAMPLE_RATE / 1000) for r in pair]
            # Common timing from channel zero for both simultaneous antenna streams.
            # Score all eight reference sequences before passing one to the CRC decoder.
            trials = [[pbch_soft_values(v, pos[0], 0, i) for v in iq] for i in range(8)]
            score = np.asarray([[r[0] for r in trial] for trial in trials])
            modes = {}
            for label, chans in (('ch0',[0]),('ch1',[1]),('combined',[0,1])):
                i = int(score[:,chans].mean(axis=1).argmax())
                soft = sum(trials[i][c][1] for c in chans)
                modes[label] = dict(ibar=i, dmrs_score=float(score[i,chans].mean()), **decode(soft, 0, i))
            periods.append(dict(pss_time_difference_samples=pos[1]-pos[0], **modes))
        cases[name] = periods
    report = {'receiver':'py3gpp 0.6.0; offline at PCI 0 hypothesis, periods decoded separately, no CRC overrides. No live attachment.',
              'cases':cases}
    (HERE/'pbch-crc.json').write_text(json.dumps(report,indent=2)+'\n',newline='\n')
    for name, rows in cases.items():
        if isinstance(rows,list):
            print(name,[(r['combined']['ibar'],r['combined']['crc_pass'],r['combined']['sfn_if_crc_pass']) for r in rows])


if __name__ == '__main__':
    main()
