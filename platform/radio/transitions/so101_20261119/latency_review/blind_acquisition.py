"""Single-frame receiver experiment. Only a decoded PBCH CRC accepts a cell."""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy.signal import fftconvolve, find_peaks

from check_pbch import HERE, ROOT, FFT_SIZE, SYMBOL_STRIDE, pbch_soft_values, decode
from compare_broadcast import BINS, ACTIVE, pss, sss

FRAME = 1228800
ACTIVE_BINS = BINS[ACTIVE]
REFERENCES = []
for nid2 in range(3):
    primary = pss(nid2)[ACTIVE]
    template = np.zeros(FFT_SIZE, np.complex64)
    template[ACTIVE_BINS] = primary
    kernel = np.fft.ifft(template).astype(np.complex64)[::-1].conj()
    secondary = np.stack([sss(n, nid2)[ACTIVE] for n in range(336)]).astype(np.float32)
    REFERENCES.append((primary, kernel, secondary))


def search_frame(v):
    v = v - v.mean(dtype=np.complex128)
    if not np.any(v):
        return {'detected':False, 'reason':'constant'}
    candidates = []
    usable = len(v) - 3 * SYMBOL_STRIDE - FFT_SIZE + 1
    for nid2, (primary, kernel, secondary) in enumerate(REFERENCES):
        energy = abs(fftconvolve(v, kernel, mode='valid')[:usable])**2
        peaks = find_peaks(energy, distance=128)[0]
        for k in peaks[np.argsort(energy[peaks])[-3:]]:
            ch = np.fft.fft(v[k:k+FFT_SIZE])[ACTIVE_BINS] * primary
            h = np.convolve(ch, np.ones(15)/15, 'same')
            at = k + 2*SYMBOL_STRIDE
            y = np.fft.fft(v[at:at+FFT_SIZE])[ACTIVE_BINS]
            corr = abs(secondary @ (y*h.conj()))**2 / (np.vdot(y,y).real * np.vdot(h,h).real)
            nid1 = int(corr.argmax())
            pci = 3*nid1+nid2
            trial = [pbch_soft_values(v,k,pci,i) for i in range(8)]
            ibar = max(range(8),key=lambda i:trial[i][0])
            dmrs_score, soft = trial[ibar]
            candidates.append((dmrs_score, float(corr[nid1]), int(k), pci, ibar, soft))
    for rank, (dmrs_score, score, k, pci, ibar, soft) in enumerate(sorted(candidates,key=lambda x:x[0],reverse=True)[:4],1):
        result = decode(soft, pci, ibar)
        if result['crc_pass']:
            return {'detected':True, 'pci':pci,'sample':k,'sfn':result['sfn_if_crc_pass'],'dmrs_rank':rank,'dmrs_score':dmrs_score,'sss_score':score}
    return {'detected':False,'reason':'no CRC pass in four ranked candidates'}


def check_site(v):
    """Independent, known-site diagnostic for one 20 ms online receiver dump."""
    v = v - v.mean(dtype=np.complex128)
    if not np.any(v):
        return {'detected':False, 'reason':'constant'}
    spectra = []
    for seq, offset in [(pss(0),0), (sss(0,0),2*SYMBOL_STRIDE)]:
        template = np.zeros(FFT_SIZE,np.complex64)
        template[ACTIVE_BINS] = seq[ACTIVE]
        kernel = np.fft.ifft(template).astype(np.complex64)[::-1].conj()
        energy = abs(fftconvolve(v[offset:],kernel,mode='valid'))**2
        spectra.append(energy[:len(v)-3*SYMBOL_STRIDE-FFT_SIZE+1])
    paired = spectra[0]*spectra[1]
    peaks = find_peaks(paired,distance=128)[0]
    for k in peaks[np.argsort(paired[peaks])[-4:]][::-1]:
        trial = [pbch_soft_values(v,k,0,i) for i in range(8)]
        ibar = max(range(8),key=lambda i:trial[i][0])
        result = decode(trial[ibar][1],0,ibar)
        if result['crc_pass']:
            return {'detected':True,'pci':0,'sample':int(k),'sfn':result['sfn_if_crc_pass']}
    return {'detected':False,'reason':'no CRC pass in four known-site candidates'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('cases',nargs='+')
    p.add_argument('--result',required=True,type=Path)
    p.add_argument('--check-site',action='store_true',help='Also test the declared PCI 0 with independent PBCH CRC')
    args = p.parse_args()
    findings = {}
    for name in args.cases:
        bench = ROOT/'private_snapshots/iq_current'/name/'ue'
        if bench.is_dir() and (bench/'packet-validity.u8').exists():
            assert np.all(np.fromfile(bench/'packet-validity.u8',dtype='u1')==1)
            path = bench/'rx-channel-0.iq16'
        else:
            path = ROOT/'private_snapshots/recent'/name/'ue/rx_sync_iq.c16'
        raw = np.fromfile(path,dtype='<i2')
        v = raw[::2].astype(np.float32) + 1j*raw[1::2].astype(np.float32)
        assert len(v) % FRAME == 0
        findings[name] = [search_frame(x) for x in v.reshape(-1,FRAME)]
        print(name,[(r.get('pci'),r.get('sfn')) for r in findings[name]],flush=True)
        if args.check_site:
            assert len(v) % (2*FRAME) == 0
            findings[name] = {'blind_frames':findings[name],'known_site_20ms':[check_site(x) for x in v.reshape(-1,2*FRAME)]}
    scope = 'Blind single-antenna offline receiver. Independent 10 ms frames, three PSS sequences, three timing candidates per sequence, all corresponding PCIs and eight PBCH DMRS indices per SSS winner. Best four DMRS candidates passed to PBCH CRC check. No preset PCI/time or combining. This exploratory design used historical and recent traces for development; not yet a live receiver or independent holdout.'
    args.result.write_text(json.dumps({'scope':scope,'known_site_mode':args.check_site,'cases':findings},indent=2)+'\n',newline='\n')


if __name__=='__main__':
    main()
