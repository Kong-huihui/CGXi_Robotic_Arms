#!/usr/bin/env python3
"""UDP RF IQ — sweep mode (fixed 10 graphs) or antenna mode (N graphs, configurable)."""
import socket, struct, argparse, select, sys, time, threading, os
from collections import deque
import numpy as np
import matplotlib
# auto-detect available GUI backend
_backend = None
for _try in ('TkAgg', 'Qt5Agg', 'GTK3Agg'):
    try:
        matplotlib.use(_try, force=True)
        import matplotlib.pyplot as _plt_test
        _backend = _try
        break
    except (ImportError, RuntimeError):
        continue
if _backend is None:
    matplotlib.use('Agg')  # headless fallback
    _backend = 'Agg'
print(f'[GUI] backend={_backend}')
matplotlib.rcParams['font.sans-serif'] = ['Noto Sans CJK JP', 'Droid Sans Fallback', 'DejaVu Sans']
matplotlib.rcParams['axes.unicode_minus'] = False
matplotlib.rcParams['figure.dpi'] = 80
matplotlib.rcParams['savefig.dpi'] = 80
import matplotlib.pyplot as plt
from matplotlib.widgets import TextBox, Button, CheckButtons

# ── Constants ────────────────────────────────────────────────────────────
MAGIC_IQ     = 0x52464441
MAGIC_HWSTAT = 0x52464444
# header: magic(4)+freq_idx(4)+ant_idx(4)+seq(4)+nsamp(4)+timestamp(8)+freq_hz(8)=36 bytes
PKT_HDR_FMT  = '<IIIIIQq'
PKT_HDR_SZ   = struct.calcsize(PKT_HDR_FMT)
CFG_MAGIC    = 0x52464443
CFG_PORT     = 9998
CFG_FMT      = '<Iqq4i4i'
CFG_SZ       = struct.calcsize(CFG_FMT)
FS           = 122.88e6
FREQ0        = 3000e6
STEP_HZ      = 100e6

# ── GUI ──────────────────────────────────────────────────────────────────
class Gui:
    def __init__(self, npts, mode, n_freqs, n_ants):
        """
        mode: 'sweep' or 'antenna'
        n_freqs: number of sweep frequencies (10 or 20)
        n_ants: number of antennas (1-4, antenna mode only)
        """
        self.n = npts
        self.mode = mode
        self.n_freqs = n_freqs
        self.n_ants = n_ants
        self.freq0 = FREQ0           # updated from HW status on first packet
        self._freq0_seeded = False   # True after first HW status received
        self.cfg_pending = False

        if mode == 'sweep':
            # sweep mode: N_FREQ freq slots, 10 fixed subplots
            self._n_slots = n_freqs
            self._n_sp    = 10
        elif mode == 'antenna':
            # antenna mode: 1 freq slot, N_ANTS subplots
            self._n_slots = n_ants       # each antenna is a "slot"
            self._n_sp    = n_ants
        else:  # normal
            # normal mode: no IQ data, just HW status
            self._n_slots = 0
            self._n_sp    = 0

        # per-slot tracking
        self._idata      = [np.zeros(npts, dtype=np.float32) for _ in range(self._n_slots)]
        self._has_data   = [False] * self._n_slots
        self._pkt_cnt    = [0] * self._n_slots
        self._last_data  = [0.0] * self._n_slots
        # per-subplot: which slot_idx is currently displayed
        self._active_slot = [-1] * self._n_sp
        self._title_shown = [''] * self._n_sp

        self._last_freq = 0
        self._last_att  = [-1]*4
        self._last_gain = [-1]*4
        self._t0        = time.time()
        self._freq_domain = False
        self._axes_init = False

        # dynamic layout
        if mode == 'sweep':
            self.fig = plt.figure(figsize=(22, 9))
            nrows, ncols = 2, 5
            left_margin = 0.20
        elif mode == 'normal':
            self.fig = plt.figure(figsize=(14, 7))
            nrows, ncols = 0, 0
            left_margin = 0.22
        elif n_ants == 1:
            self.fig = plt.figure(figsize=(14, 7))
            nrows, ncols = 1, 1
            left_margin = 0.22
        elif n_ants == 2:
            self.fig = plt.figure(figsize=(18, 7))
            nrows, ncols = 1, 2
            left_margin = 0.20
        elif n_ants == 3:
            self.fig = plt.figure(figsize=(22, 7))
            nrows, ncols = 1, 3
            left_margin = 0.18
        else:  # 4 antennas
            self.fig = plt.figure(figsize=(20, 9))
            nrows, ncols = 2, 2
            left_margin = 0.20

        self._nrows = nrows
        self._ncols = ncols

        # ── Build control panel ──────────────────────────────────────────
        self._build_control_panel()

        # ── Plot Grid ────────────────────────────────────────────────────
        self.li = []
        self._age_text = []
        if nrows > 0 and ncols > 0:
            gs = self.fig.add_gridspec(nrows, ncols, left=left_margin, right=0.98,
                                        top=0.93, bottom=0.06,
                                        hspace=0.40, wspace=0.30)
            self.ax = np.empty((nrows, ncols), dtype=object)
            C = ['#1f77b4','#ff7f0e','#2ca02c','#d62728','#9467bd',
                 '#8c564b','#e377c2','#7f7f7f','#bcbd22','#17becf']
            for r in range(nrows):
                for c in range(ncols):
                    sp = r * ncols + c
                    if sp >= self._n_sp:
                        break
                    a = self.fig.add_subplot(gs[r, c])
                    self.ax[r, c] = a
                    a.set_facecolor('#0a0a0f')
                    a.set_xlim(0, npts - 1); a.set_ylim(-50, 50)
                    a.set_xlabel('sample'); a.set_ylabel('I amp')
                    li, = a.plot([], [], color=C[sp % len(C)], lw=0.8)
                    a.set_title('', fontsize=9, fontweight='bold')
                    self.li.append(li)
                    at = a.text(0.02, 0.95, '', transform=a.transAxes,
                                fontsize=5, color='#00ff88', va='top',
                                fontfamily='monospace')
                    self._age_text.append(at)
        else:
            self.ax = np.empty((0, 0), dtype=object)

        self._title()
        self._last_fd_mode = False
        self._last_age     = [''] * self._n_slots
        self._loop_cnt     = 0
        sys.stdout.flush()

    # ── Control panel builder ───────────────────────────────────────────
    def _build_control_panel(self):
        panel_w = 0.17
        panel = self.fig.add_axes([0.02, 0.04, panel_w, 0.92])
        panel.set_facecolor('#12122a')
        panel.set_xticks([]); panel.set_yticks([])
        for sp in panel.spines.values():
            sp.set_color('#404080'); sp.set_linewidth(1.5)
        panel.set_title('CONTROLS', fontsize=11, fontweight='bold',
                        color='#aaaacc', pad=8)

        cxl  = 0.038;  cxr  = 0.106
        cw_h = 0.060;  cw_f = cw_h * 2 + (cxr - cxl - cw_h)
        ch   = 0.032;  lblc = '#aabbcc'

        def _lbl(x, y, text, fs=9):
            self.fig.text(x, y, text, fontsize=fs, color=lblc)

        def _tb(ax, init):
            tb = TextBox(ax, '', initial=init, textalignment='center')
            tb.label.set_fontsize(9)
            return tb

        # Freq
        y = 0.90
        if self.mode == 'sweep':
            _lbl(cxl, y + ch + 0.004, 'Freq (MHz) [RO]')
        else:
            _lbl(cxl, y + ch + 0.004, 'Freq (MHz)')
        y = 0.86
        self.fbx = TextBox(self.fig.add_axes([cxl, y, cw_f, ch]), '',
                           initial=f'{self.freq0/1e6:.0f}')
        self.fbx.label.set_fontsize(9)
        if self.mode == 'sweep':
            self.fbx.set_active(False)   # read-only in sweep mode
        self._freq_log = self.fig.text(
            cxl + cw_f / 2, 0.828, '', fontsize=8,
            color='#ff9966', ha='center', va='top', fontfamily='monospace')

        # TxAtt x4
        y = 0.81
        _lbl(cxl, y + ch + 0.004, 'TxAtt (dB)  [0–40]')
        bw = 0.028;  gap = 0.007
        bx4 = [cxl + i * (bw + gap) for i in range(4)]
        bc4 = [bx + bw / 2 for bx in bx4]
        for i, lbl in enumerate(['0', '1', '2', '3']):
            self.fig.text(bc4[i], 0.775, lbl, fontsize=7, color=lblc, ha='center')
        y = 0.745
        self.txatt_bx = [None] * 4
        for i in range(4):
            self.txatt_bx[i] = _tb(self.fig.add_axes([bx4[i], y, bw, ch]), '20')

        # RxGain x4
        y = 0.690
        _lbl(cxl, y + ch + 0.004, 'RxGain (dB) [0–30]')
        for i, lbl in enumerate(['0', '1', '2', '3']):
            self.fig.text(bc4[i], 0.655, lbl, fontsize=7, color=lblc, ha='center')
        y = 0.625
        self.rxgain_bx = [None] * 4
        for i in range(4):
            self.rxgain_bx[i] = _tb(self.fig.add_axes([bx4[i], y, bw, ch]), '10')

        # Set button
        by = 0.545
        self.btn = Button(self.fig.add_axes([cxl, by, cw_f, ch + 0.008]),
                          'Set', color='#2a2a4a', hovercolor='#3a3a6a')
        self.btn.label.set_color('#cccccc')
        self.btn.label.set_fontsize(10)
        if self.mode == 'sweep':
            self.btn.label.set_color('#555555')  # disabled look
        else:
            self.btn.on_clicked(self._set)

        # Frequency-domain checkbox
        cy = 0.460
        self._chk_ax = self.fig.add_axes([cxl, cy, cw_f, 0.07])
        self._chk_ax.set_facecolor('#12122a')
        for sp in self._chk_ax.spines.values():
            sp.set_visible(False)
        self._chk_ax.tick_params(left=False, bottom=False,
                                  labelleft=False, labelbottom=False)
        self._chk_fd = CheckButtons(self._chk_ax, ['频域 (FFT)'],
                                     actives=[False])
        # CheckBox styling (matplotlib 3.5 compatible API)
        for rect in self._chk_fd.rectangles:
            rect.set_edgecolor('#8899bb')
            rect.set_facecolor('#1a1a3a')
            rect.set_linewidth(1.5)
        for l1, l2 in self._chk_fd.lines:
            l1.set_color('#00cc88')
            l1.set_linewidth(2)
            l2.set_color('#00cc88')
            l2.set_linewidth(2)
        for label in self._chk_fd.labels:
            label.set_color('#aabbcc')
            label.set_fontsize(9)
        self._chk_fd.on_clicked(self._on_chk)

        # Stats area
        self._stats_text = self.fig.text(
            cxl + cw_f / 2, 0.38, '', fontsize=7,
            color='#557788', ha='center', va='top', fontfamily='monospace')

        # Mode indicator
        if self.mode == 'sweep':
            mode_str = 'SWEEP'
        elif self.mode == 'antenna':
            mode_str = f'ANT x{self.n_ants}'
        else:
            mode_str = 'NORMAL'
        self._mode_text = self.fig.text(
            cxl + cw_f / 2, 0.06, f'MODE: {mode_str}', fontsize=9,
            color='#ff9966', ha='center', va='center',
            fontweight='bold', fontfamily='monospace')

    # ── Title ───────────────────────────────────────────────────────────
    def _title(self):
        if self.mode == 'sweep':
            info = f'{self.n_freqs} freqs  |  10 graphs'
        elif self.mode == 'antenna':
            info = f'{self.n_ants} antennas  |  freq configurable'
        else:
            info = 'no IQ data'
        self.fig.suptitle(f'RF IQ — {self.mode.upper()}  |  {FS/1e6:.2f} MHz  |  '
                          f'{self.n} pts  |  {info}',
                          fontweight='bold', x=0.58)

    # ── Button callback ─────────────────────────────────────────────────
    def _set(self, event):
        if self.mode == 'antenna':
            self.cfg_pending = True

    # ── Freq-domain checkbox callback ───────────────────────────────────
    def _on_chk(self, label):
        self._freq_domain = not self._freq_domain

    # ── Send config to C via UDP ────────────────────────────────────────
    def send_config(self, cfg_sock):
        if self.mode == 'sweep':
            self.cfg_pending = False
            return   # sweep mode: freq not configurable from GUI
        try: f = int(float(self.fbx.text) * 1e6)
        except ValueError: f = int(self.freq0)
        att  = [20, 20, 20, 20]
        gain = [10, 10, 10, 10]
        for i in range(4):
            try: att[i]  = max(0, min(40, int(self.txatt_bx[i].text)))
            except ValueError: pass
            try: gain[i] = max(0, min(30, int(self.rxgain_bx[i].text)))
            except ValueError: pass
        pkt = struct.pack(CFG_FMT, CFG_MAGIC, f, f, *att, *gain)
        cfg_sock.sendto(pkt, ('127.0.0.1', CFG_PORT))
        print(f"[CFG] freq={f/1e6:.3f}MHz  txatt={att}  rxgain={gain}")
        sys.stdout.flush()
        self.cfg_pending = False

    # ── Update input boxes from HW status ──────────────────────────────
    def update_status(self, freq_tx, freq_rx, tx_att, rx_gain):
        fmhz = int(freq_tx / 1e6)

        # Seed freq0 from HW if not provided via CLI
        if not self._freq0_seeded and freq_tx > 0:
            self.freq0 = int(freq_tx)
            self._freq0_seeded = True

        if fmhz != self._last_freq:
            elapsed = time.time() - self._t0
            print(f"\n[HW] FREQ: {self._last_freq} → {fmhz} MHz  "
                  f"(elapsed={elapsed:.1f}s)")
            self._freq_log.set_text(
                f"FREQ: {self._last_freq}→{fmhz} MHz\nT+{elapsed:.0f}s")
            self.fbx.set_val(f'{fmhz}')
            self._last_freq = fmhz
        for i in range(4):
            if tx_att[i] != self._last_att[i]:
                self._last_att[i] = tx_att[i]
                self.txatt_bx[i].set_val(str(tx_att[i]))
            if rx_gain[i] != self._last_gain[i]:
                self._last_gain[i] = rx_gain[i]
                self.rxgain_bx[i].set_val(str(rx_gain[i]))
        sys.stdout.flush()

    # ── Store I data + route to correct slot ────────────────────────────
    def push_i(self, freq_idx, ant_idx, freq_hz, i16):
        """Route IQ data to the correct slot based on mode.
        freq_hz: absolute frequency in Hz (from UDP packet)."""
        if self.mode == 'sweep':
            # sweep mode: slot = freq_idx (0..N_FREQ-1)
            # only accept ant_idx==0 (main antenna for sweep)
            if ant_idx != 0 or freq_idx >= self._n_slots:
                return
            slot = freq_idx
            # back-calculate base frequency from absolute freq
            self.freq0 = int(freq_hz - freq_idx * STEP_HZ)
            self._freq0_seeded = True
            # update freq display
            fmhz = int(freq_hz / 1e6)
            if fmhz != self._last_freq:
                elapsed = time.time() - self._t0
                print(f"\n[IQ] FREQ: {self._last_freq} → {fmhz} MHz  "
                      f"(elapsed={elapsed:.1f}s)")
                self._freq_log.set_text(
                    f"FREQ: {self._last_freq}→{fmhz} MHz\nT+{elapsed:.0f}s")
                self.fbx.set_val(f'{fmhz}')
                self._last_freq = fmhz
        else:
            # antenna mode: slot = ant_idx (0..N_ANTS-1)
            if ant_idx >= self._n_slots:
                return
            slot = ant_idx
            # update fixed frequency from packet
            if not self._freq0_seeded or freq_hz != self.freq0:
                self.freq0 = int(freq_hz)
                self._freq0_seeded = True
                fmhz = int(freq_hz / 1e6)
                if fmhz != self._last_freq:
                    self._last_freq = fmhz
                    self.fbx.set_val(f'{fmhz}')

        n = min(len(i16), self.n)
        self._idata[slot][:n] = i16[-n:]
        self._has_data[slot] = True
        self._pkt_cnt[slot] += 1
        self._last_data[slot] = time.time()

        # map slot to subplot
        if self.mode == 'sweep':
            # freq 0→sp0, freq 10→sp0, freq 1→sp1, etc.
            self._active_slot[freq_idx % self._n_sp] = freq_idx
        else:
            # antenna mode: ant 0→sp0, ant 1→sp1, etc.
            self._active_slot[ant_idx] = ant_idx

    # ── Plot update ─────────────────────────────────────────────────────
    def update_plot(self):
        now = time.time()
        self._loop_cnt += 1
        upd_age = (self._loop_cnt % 10 == 0)
        fd = self._freq_domain

        # mode switch → re-init all axes next pass
        if fd != self._last_fd_mode:
            self._last_fd_mode = fd
            self._axes_init = False
            for sp in range(self._n_sp):
                a = self.ax.flat[sp]
                a.set_xlabel('MHz' if fd else 'sample')
                a.set_ylabel('dB' if fd else 'I amp')

        # batch init xlim/ylim for all subplots once
        if not self._axes_init:
            for sp in range(self._n_sp):
                a = self.ax.flat[sp]
                if fd:
                    a.set_xlim(0, FS / 2e6)
                    a.set_ylim(-20, 80)
                else:
                    a.set_xlim(0, self.n - 1)
                    a.set_ylim(-50, 50)
            self._axes_init = True

        for sp in range(self._n_sp):
            si = self._active_slot[sp]
            if si < 0 or not self._has_data[si]:
                if upd_age and self._last_age[sp] != 'no data':
                    self._last_age[sp] = 'no data'
                    self._age_text[sp].set_text('no data')
                    self._age_text[sp].set_color('#ff4444')
                continue

            # update subplot title
            if self.mode == 'sweep':
                fmhz = int((self.freq0 + si * STEP_HZ) / 1e6)
                ttl = f'{fmhz} MHz'
            else:
                ttl = f'Ant {si}'
            if ttl != self._title_shown[sp]:
                self._title_shown[sp] = ttl
                self.ax.flat[sp].set_title(ttl, fontsize=9, fontweight='bold')

            # data-age indicator (throttled)
            if upd_age:
                age = now - self._last_data[si]
                if age < 1.0:       new = 'LIVE'
                elif age < 10.0:    new = f'{age:.0f}s ago'
                else:               new = f'{age:.0f}s stale'
                if new != self._last_age[sp]:
                    self._last_age[sp] = new
                    self._age_text[sp].set_text(new)
                    c = '#ff4444' if ('no data' in new or 'stale' in new) else \
                        '#ffcc00' if 'ago' in new else '#00ff88'
                    self._age_text[sp].set_color(c)

            d = self._idata[si]
            a = self.ax.flat[sp]

            if fd:
                fft  = np.fft.rfft(d)
                mag  = 20 * np.log10(np.abs(fft) + 1e-12)
                x_fd = np.fft.rfftfreq(len(d), 1.0 / FS) / 1e6
                self.li[sp].set_data(x_fd, mag)
                mx = float(np.max(mag[1:]))
                yl = a.get_ylim()
                if mx > yl[1] * 0.85 or mx < yl[1] * 0.3:
                    lo = max(float(np.min(mag)), mx - 80)
                    hi = mx + 10
                    a.set_ylim(lo, hi)
            else:
                self.li[sp].set_data(np.arange(self.n), d)
                mx = float(np.max(np.abs(d)))
                yl = a.get_ylim()
                if mx > yl[1] * 0.85 or mx < yl[1] * 0.3:
                    a.set_ylim(-max(mx * 1.2, 10), max(mx * 1.2, 10))

        # stats every ~2s
        if self._loop_cnt % 40 == 0:
            total = sum(self._pkt_cnt)
            if total > 0:
                cnts = ' '.join(f'{self._pkt_cnt[i]:5d}' for i in range(self._n_slots))
                self._stats_text.set_text(
                    f'PKT: {cnts}\n'
                    f'total: {total}'
                )

# ── Main ─────────────────────────────────────────────────────────────────
def main():
    p = argparse.ArgumentParser()
    p.add_argument('--port', type=int, default=9999)
    p.add_argument('--disp-samps', type=int, default=2048)
    p.add_argument('--mode', choices=['normal', 'sweep', 'antenna'], default='sweep',
                   help='normal=no IQ data, sweep=freq sweep, antenna=multi-antenna IQ')
    p.add_argument('--freqs', type=int, default=10,
                   help='number of sweep frequencies (10 or 20, sweep mode only)')
    p.add_argument('--ants', type=int, default=4,
                   help='number of antennas (1-4, antenna mode only)')
    a = p.parse_args()

    if a.mode == 'sweep' and a.freqs not in (10, 20):
        print(f"Warning: --freqs should be 10 or 20, got {a.freqs}")
    if a.mode == 'antenna' and not (1 <= a.ants <= 4):
        print(f"Warning: --ants should be 1-4, got {a.ants}")

    print(f"[MODE] {a.mode}  freqs={a.freqs}  ants={a.ants}")

    rx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx_sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    rx_sock.bind(('0.0.0.0', a.port)); rx_sock.setblocking(False)
    cfg_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    actual_buf = rx_sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
    print(f"[RX] port {a.port}  buf={actual_buf//1024}KB"); sys.stdout.flush()

    gui = Gui(a.disp_samps, a.mode, a.freqs, a.ants)

    plt.ion()  # explicit interactive mode
    plt.show(block=False); plt.pause(1.0)
    print("[GUI] ready"); sys.stdout.flush()

    # ── UDP receiver thread (independent from GUI) ──────────────────────
    pkt_deq = deque(maxlen=5000)
    stop_evt = threading.Event()

    def _recv_thread():
        os.sched_setaffinity(0, {9})
        while not stop_evt.is_set():
            ready, _, _ = select.select([rx_sock], [], [], 0.1)
            if not ready:
                continue
            try: raw = rx_sock.recv(65536)
            except: continue
            if raw:
                pkt_deq.append(raw)

    recv_t = threading.Thread(target=_recv_thread, daemon=True)
    recv_t.start()

    os.sched_setaffinity(0, {8})

    pkt_n = 0
    last_gui = 0.0
    GUI_INTV = 0.04
    try:
        while plt.fignum_exists(gui.fig.number):
            # drain all queued packets first
            while pkt_deq:
                raw = pkt_deq.popleft()

                if len(raw) >= CFG_SZ and \
                   struct.unpack_from('<I', raw)[0] == MAGIC_HWSTAT:
                    _, ft, fr, ta0, ta1, ta2, ta3, \
                       rg0, rg1, rg2, rg3 = struct.unpack_from(CFG_FMT, raw)
                    gui.update_status(ft, fr,
                                      [ta0, ta1, ta2, ta3],
                                      [rg0, rg1, rg2, rg3])
                else:
                    off = 0
                    while off + PKT_HDR_SZ <= len(raw):
                        mag, fi, ai, seq, ns, ts, freq_hz = \
                            struct.unpack_from(PKT_HDR_FMT, raw, off)
                        off += PKT_HDR_SZ
                        if mag != MAGIC_IQ: break
                        nb = ns * 4
                        if off + nb > len(raw): break
                        riq = np.frombuffer(raw, dtype='<i4', count=ns, offset=off)
                        off += nb
                        i16 = (riq & 0xFFFF).astype(np.int16).astype(np.float32)
                        if pkt_n < 3:
                            print(f"[PKT #{pkt_n}] freq_idx={fi} ant_idx={ai} "
                                  f"freq={freq_hz/1e6:.3f}MHz "
                                  f"max|I|={np.max(np.abs(i16)):.0f}")
                            sys.stdout.flush()
                        gui.push_i(fi, ai, freq_hz, i16)
                        pkt_n += 1

            now = time.time()
            if now - last_gui >= GUI_INTV:
                gui.update_plot()
                gui.fig.canvas.draw_idle()
                if gui.cfg_pending:
                    gui.send_config(cfg_sock)
                last_gui = now

            if pkt_deq:
                continue
            gui.fig.canvas.flush_events()
            time.sleep(0.005)

    except KeyboardInterrupt:
        pass
    finally:
        stop_evt.set()
        recv_t.join(timeout=1)
        rx_sock.close(); cfg_sock.close(); plt.close('all')
        print(f"\n=== FINAL STATS (total pkts: {pkt_n}) ===")
        for si in range(gui._n_slots):
            if gui.mode == 'sweep':
                f_mhz = (gui.freq0 + si * STEP_HZ) / 1e6
                label = f'{f_mhz:.0f} MHz'
            else:
                label = f'Ant {si}'
            print(f"  {label:12s}:  {gui._pkt_cnt[si]:6d} pkts")
        print("done."); sys.stdout.flush()

if __name__ == '__main__': main()
