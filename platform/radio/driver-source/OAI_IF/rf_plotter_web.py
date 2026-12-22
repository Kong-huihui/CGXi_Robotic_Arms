#!/usr/bin/env python3
"""UDP RF IQ — headless (Agg) renderer + PNG over HTTP.

Same functionality as rf_plotter.py (normal / sweep / antenna modes), but the
matplotlib GTK window is replaced by off-screen Agg rendering: frames are
encoded to PNG in memory and served over HTTP.  The browser page reloads the
image and the status panel once per second.  The matplotlib control widgets
(TextBox / Button / CheckButtons) become HTML form controls that POST back and
emit the same UDP config packet.

    python3 rf_plotter_web.py --mode sweep   --freqs 10
    python3 rf_plotter_web.py --mode antenna --ants 4

浏览器打开 http://localhost:8888
远程 SSH 请用隧道: ssh -N -L 8888:localhost:8888 <user>@<host>
内网/frp 直连需显式放开监听: --http-host 0.0.0.0
"""
import socket, struct, argparse, select, sys, time, threading, os, io, json, signal
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import numpy as np
import matplotlib
matplotlib.use('Agg')                     # headless — must precede pyplot
matplotlib.rcParams['font.sans-serif'] = ['Noto Sans CJK JP', 'Droid Sans Fallback', 'DejaVu Sans']
matplotlib.rcParams['axes.unicode_minus'] = False
matplotlib.rcParams.update({
    'figure.dpi'      : 80,
    'savefig.dpi'     : 80,
    'figure.facecolor': '#12121c',
    'savefig.facecolor': '#12121c',
    'axes.facecolor'  : '#0a0a0f',
    'axes.edgecolor'  : '#404060',
    'axes.labelcolor' : '#aabbcc',
    'xtick.color'     : '#8899aa',
    'ytick.color'     : '#8899aa',
    'text.color'      : '#ccddee',
})
import matplotlib.pyplot as plt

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

REFRESH_MS   = 1000          # browser auto-refresh period


# ── Plotter (headless) ───────────────────────────────────────────────────
class Plotter:
    def __init__(self, npts, mode, n_freqs, n_ants):
        """
        mode: 'normal', 'sweep' or 'antenna'
        n_freqs: number of sweep frequencies (10 or 20)
        n_ants: number of antennas (1-4, antenna mode only)
        """
        self.n = npts
        self.mode = mode
        self.n_freqs = n_freqs
        self.n_ants = n_ants
        self.freq0 = FREQ0           # updated from HW status on first packet
        self._freq0_seeded = False   # True after first HW status received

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

        # control-panel state (was matplotlib widgets, now HTML form state)
        self.freq_mhz  = int(self.freq0 / 1e6)
        self.tx_att    = [20, 20, 20, 20]
        self.rx_gain   = [10, 10, 10, 10]
        self._freq_log = ''
        self._cfg_log  = ''

        # render / data synchronisation
        self._lock        = threading.Lock()   # guards sample buffers
        self._render_lock = threading.Lock()   # serialises figure access
        self._png_cache   = None
        self._png_ts      = 0.0
        self._frames      = 0

        # dynamic layout (no control panel — controls live in the HTML page)
        if mode == 'sweep':
            self.fig = plt.figure(figsize=(22, 9))
            nrows, ncols = 2, 5
        elif mode == 'normal':
            self.fig = plt.figure(figsize=(14, 7))
            nrows, ncols = 0, 0
        elif n_ants == 1:
            self.fig = plt.figure(figsize=(14, 7))
            nrows, ncols = 1, 1
        elif n_ants == 2:
            self.fig = plt.figure(figsize=(18, 7))
            nrows, ncols = 1, 2
        elif n_ants == 3:
            self.fig = plt.figure(figsize=(22, 7))
            nrows, ncols = 1, 3
        else:  # 4 antennas
            self.fig = plt.figure(figsize=(20, 9))
            nrows, ncols = 2, 2

        self._nrows = nrows
        self._ncols = ncols

        # ── Plot Grid ────────────────────────────────────────────────────
        self.li = []
        self._age_text = []
        if nrows > 0 and ncols > 0:
            gs = self.fig.add_gridspec(nrows, ncols, left=0.05, right=0.985,
                                        top=0.91, bottom=0.07,
                                        hspace=0.40, wspace=0.28)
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
                                fontsize=7, color='#00ff88', va='top',
                                fontfamily='monospace')
                    self._age_text.append(at)
        else:
            self.ax = np.empty((0, 0), dtype=object)
            self.fig.text(0.5, 0.5, 'NORMAL MODE\nno IQ data',
                          ha='center', va='center', fontsize=26,
                          fontweight='bold', color='#445577',
                          fontfamily='monospace')

        self._title()
        self._last_fd_mode = False
        self._last_age     = [''] * self._n_slots
        sys.stdout.flush()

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
                          fontweight='bold')

    # ── Send config to C via UDP (called from HTTP thread) ──────────────
    def send_config(self, cfg_sock, freq_mhz, att, gain):
        if self.mode == 'sweep':
            return 'sweep mode: frequency/gain not configurable from GUI'
        try: f = int(float(freq_mhz) * 1e6)
        except (TypeError, ValueError): f = int(self.freq0)
        a4 = list(self.tx_att)
        g4 = list(self.rx_gain)
        for i in range(4):
            try: a4[i] = max(0, min(40, int(att[i])))
            except (TypeError, ValueError, IndexError): pass
            try: g4[i] = max(0, min(30, int(gain[i])))
            except (TypeError, ValueError, IndexError): pass
        pkt = struct.pack(CFG_FMT, CFG_MAGIC, f, f, *a4, *g4)
        cfg_sock.sendto(pkt, ('127.0.0.1', CFG_PORT))
        self.freq_mhz = int(f / 1e6)
        self.tx_att   = a4
        self.rx_gain  = g4
        msg = f'freq={f/1e6:.3f}MHz  txatt={a4}  rxgain={g4}'
        self._cfg_log = f'T+{time.time()-self._t0:.0f}s  {msg}'
        print(f"[CFG] {msg}")
        sys.stdout.flush()
        return msg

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
            self._freq_log = f"FREQ: {self._last_freq}→{fmhz} MHz  T+{elapsed:.0f}s"
            self.freq_mhz  = fmhz
            self._last_freq = fmhz
        for i in range(4):
            if tx_att[i] != self._last_att[i]:
                self._last_att[i] = tx_att[i]
                self.tx_att[i] = tx_att[i]
            if rx_gain[i] != self._last_gain[i]:
                self._last_gain[i] = rx_gain[i]
                self.rx_gain[i] = rx_gain[i]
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
                self._freq_log = f"FREQ: {self._last_freq}→{fmhz} MHz  T+{elapsed:.0f}s"
                self.freq_mhz   = fmhz
                self._last_freq = fmhz
        elif self.mode == 'antenna':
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
                    self.freq_mhz   = fmhz
        else:
            return   # normal mode: no IQ plots

        n = min(len(i16), self.n)
        with self._lock:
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

    # ── Freq-domain toggle (HTML checkbox) ──────────────────────────────
    def set_freq_domain(self, on):
        self._freq_domain = bool(on)

    # ── Plot update ─────────────────────────────────────────────────────
    def update_plot(self):
        now = time.time()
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

        # snapshot under lock so savefig never reads a buffer mid-write
        with self._lock:
            active = list(self._active_slot)
            snap = {}
            for si in set(s for s in active if s >= 0):
                if self._has_data[si]:
                    snap[si] = (self._idata[si].copy(), self._last_data[si])

        for sp in range(self._n_sp):
            si = active[sp]
            if si < 0 or si not in snap:
                if self._last_age[sp] != 'no data':
                    self._last_age[sp] = 'no data'
                    self._age_text[sp].set_text('no data')
                    self._age_text[sp].set_color('#ff4444')
                continue

            d, t_last = snap[si]

            # update subplot title
            if self.mode == 'sweep':
                fmhz = int((self.freq0 + si * STEP_HZ) / 1e6)
                ttl = f'{fmhz} MHz'
            else:
                ttl = f'Ant {si}'
            if ttl != self._title_shown[sp]:
                self._title_shown[sp] = ttl
                self.ax.flat[sp].set_title(ttl, fontsize=9, fontweight='bold')

            # data-age indicator
            age = now - t_last
            if age < 1.0:       new = 'LIVE'
            elif age < 10.0:    new = f'{age:.0f}s ago'
            else:               new = f'{age:.0f}s stale'
            if new != self._last_age[sp]:
                self._last_age[sp] = new
                self._age_text[sp].set_text(new)
                c = '#ff4444' if ('no data' in new or 'stale' in new) else \
                    '#ffcc00' if 'ago' in new else '#00ff88'
                self._age_text[sp].set_color(c)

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

    # ── Agg render → PNG bytes ──────────────────────────────────────────
    def render_png(self, max_age=0.25):
        """Redraw and encode to PNG.  Cached briefly so concurrent browser
        tabs share one render."""
        with self._render_lock:
            now = time.time()
            if self._png_cache is not None and now - self._png_ts < max_age:
                return self._png_cache
            self.update_plot()
            buf = io.BytesIO()
            self.fig.savefig(buf, format='png')
            self._png_cache = buf.getvalue()
            self._png_ts    = now
            self._frames   += 1
            return self._png_cache

    # ── Status snapshot for the HTML panel ──────────────────────────────
    def status(self, pkt_n):
        now = time.time()
        with self._lock:
            cnt  = list(self._pkt_cnt)
            last = list(self._last_data)
            has  = list(self._has_data)
        slots = []
        for si in range(self._n_slots):
            if self.mode == 'sweep':
                label = f'{(self.freq0 + si * STEP_HZ)/1e6:.0f} MHz'
            else:
                label = f'Ant {si}'
            age = (now - last[si]) if has[si] else -1.0
            slots.append({'label': label, 'pkts': cnt[si], 'age': round(age, 1)})
        return {
            'mode'      : self.mode,
            'freq_mhz'  : self.freq_mhz,
            'tx_att'    : self.tx_att,
            'rx_gain'   : self.rx_gain,
            'freq_domain': self._freq_domain,
            'freq_log'  : self._freq_log,
            'cfg_log'   : self._cfg_log,
            'uptime'    : round(now - self._t0, 1),
            'total_pkts': pkt_n,
            'frames'    : self._frames,
            'slots'     : slots,
        }


# ── HTML page ────────────────────────────────────────────────────────────
PAGE = r"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<title>RF IQ — __MODE__</title>
<style>
 *{box-sizing:border-box}
 body{margin:0;background:#0b0b12;color:#ccddee;
      font:13px/1.5 "DejaVu Sans Mono",Consolas,monospace;display:flex}
 #panel{width:250px;flex:0 0 250px;height:100vh;overflow-y:auto;
        background:#12122a;border-right:1px solid #404080;padding:12px}
 #panel h2{margin:0 0 10px;font-size:14px;color:#aaaacc;text-align:center;
           letter-spacing:2px}
 fieldset{border:1px solid #303060;border-radius:4px;margin:0 0 12px;padding:8px}
 legend{color:#aabbcc;font-size:11px;padding:0 4px}
 input[type=number]{width:100%;background:#1a1a3a;border:1px solid #404080;
        color:#e0e8f0;padding:4px;border-radius:3px;font:inherit;text-align:center}
 input:disabled{opacity:.45}
 .row{display:flex;gap:5px}
 .row>div{flex:1;text-align:center}
 .row small{color:#8899aa;font-size:10px}
 button{width:100%;background:#2a2a4a;border:1px solid #404080;color:#cccccc;
        padding:7px;border-radius:3px;font:inherit;cursor:pointer}
 button:hover:enabled{background:#3a3a6a}
 button:disabled{color:#555;cursor:not-allowed}
 label.chk{display:flex;align-items:center;gap:8px;color:#aabbcc;cursor:pointer}
 #log{color:#ff9966;font-size:11px;min-height:2.4em;word-break:break-all}
 #cfglog{color:#66cc99;font-size:11px;word-break:break-all}
 #stats{color:#557788;font-size:11px;white-space:pre}
 #mode{color:#ff9966;font-weight:bold;text-align:center;letter-spacing:1px}
 #main{flex:1;display:flex;align-items:flex-start;justify-content:center;
       padding:8px;overflow:auto}
 #plot{max-width:100%;height:auto;border:1px solid #303060;border-radius:4px}
 #live{position:fixed;right:14px;top:10px;font-size:11px;color:#00ff88}
</style></head><body>
<div id="panel">
  <h2>CONTROLS</h2>
  <div id="mode">MODE: __MODESTR__</div>
  <fieldset><legend>Freq (MHz)__RO__</legend>
    <input type="number" id="freq" value="__FREQ__" __DIS__>
    <div id="log"></div>
  </fieldset>
  <fieldset><legend>TxAtt (dB) [0–40]</legend>
    <div class="row">
      <div><small>0</small><input type="number" id="att0" min="0" max="40" value="20" __DIS__></div>
      <div><small>1</small><input type="number" id="att1" min="0" max="40" value="20" __DIS__></div>
      <div><small>2</small><input type="number" id="att2" min="0" max="40" value="20" __DIS__></div>
      <div><small>3</small><input type="number" id="att3" min="0" max="40" value="20" __DIS__></div>
    </div>
  </fieldset>
  <fieldset><legend>RxGain (dB) [0–30]</legend>
    <div class="row">
      <div><small>0</small><input type="number" id="gain0" min="0" max="30" value="10" __DIS__></div>
      <div><small>1</small><input type="number" id="gain1" min="0" max="30" value="10" __DIS__></div>
      <div><small>2</small><input type="number" id="gain2" min="0" max="30" value="10" __DIS__></div>
      <div><small>3</small><input type="number" id="gain3" min="0" max="30" value="10" __DIS__></div>
    </div>
  </fieldset>
  <button id="set" __DIS__>Set</button>
  <div id="cfglog"></div>
  <fieldset style="margin-top:12px">
    <label class="chk"><input type="checkbox" id="fd"> 频域 (FFT)</label>
  </fieldset>
  <fieldset><legend>STATS</legend><div id="stats">waiting…</div></fieldset>
</div>
<div id="main"><img id="plot" alt="plot"></div>
<div id="live">● <span id="fps">--</span></div>
<script>
const REFRESH = __REFRESH__;
const IDS = ['att0','att1','att2','att3','gain0','gain1','gain2','gain3'];
let dirty = false;            // user is editing — don't clobber the inputs
document.querySelectorAll('input').forEach(el => {
  el.addEventListener('focus', () => dirty = true);
  el.addEventListener('blur',  () => setTimeout(() => dirty = false, 3000));
});

function refreshImg() {
  const im = new Image();
  im.onload  = () => { document.getElementById('plot').src = im.src; };
  im.src = '/plot.png?t=' + Date.now();
}

async function refreshStatus() {
  try {
    const s = await (await fetch('/api/status', {cache: 'no-store'})).json();
    document.getElementById('log').textContent    = s.freq_log || '';
    document.getElementById('cfglog').textContent = s.cfg_log  || '';
    document.getElementById('fps').textContent =
      'T+' + s.uptime.toFixed(0) + 's  pkts ' + s.total_pkts;
    let t = '';
    for (const sl of s.slots) {
      const age = sl.age < 0 ? 'no data'
                : sl.age < 1 ? 'LIVE'
                : sl.age.toFixed(0) + 's';
      t += sl.label.padEnd(10) + String(sl.pkts).padStart(7) + '  ' + age + '\n';
    }
    t += '-'.repeat(26) + '\ntotal' + String(s.total_pkts).padStart(12);
    document.getElementById('stats').textContent = t;
    if (!dirty) {
      document.getElementById('freq').value = s.freq_mhz;
      for (let i = 0; i < 4; i++) {
        document.getElementById('att'  + i).value = s.tx_att[i];
        document.getElementById('gain' + i).value = s.rx_gain[i];
      }
    }
    document.getElementById('fd').checked = s.freq_domain;
  } catch (e) { document.getElementById('fps').textContent = 'offline'; }
}

document.getElementById('set').onclick = async () => {
  const p = new URLSearchParams();
  p.set('freq', document.getElementById('freq').value);
  IDS.forEach(id => p.set(id, document.getElementById(id).value));
  const r = await (await fetch('/api/config', {method: 'POST', body: p})).json();
  document.getElementById('cfglog').textContent = r.msg;
  dirty = false;
};

document.getElementById('fd').onchange = async (e) => {
  await fetch('/api/fd?on=' + (e.target.checked ? 1 : 0));
  refreshImg();
};

function tick() { refreshImg(); refreshStatus(); }
tick();
setInterval(tick, REFRESH);
</script></body></html>
"""


def build_page(plotter):
    if plotter.mode == 'sweep':
        modestr = 'SWEEP'
    elif plotter.mode == 'antenna':
        modestr = f'ANT x{plotter.n_ants}'
    else:
        modestr = 'NORMAL'
    ro = plotter.mode != 'antenna'
    return (PAGE.replace('__MODE__', plotter.mode.upper())
                .replace('__MODESTR__', modestr)
                .replace('__RO__', ' [RO]' if ro else '')
                .replace('__DIS__', 'disabled' if ro else '')
                .replace('__FREQ__', str(plotter.freq_mhz))
                .replace('__REFRESH__', str(REFRESH_MS)))


# ── HTTP server ──────────────────────────────────────────────────────────
def make_handler(plotter, cfg_sock, ctx):
    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a):
            pass                                  # keep stdout for RF logs

        def _send(self, code, ctype, body, cache=False):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            if not cache:
                self.send_header('Cache-Control', 'no-store, max-age=0')
            self.end_headers()
            try: self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError): pass

        def _json(self, obj):
            self._send(200, 'application/json', json.dumps(obj).encode())

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ('/', '/index.html'):
                self._send(200, 'text/html; charset=utf-8',
                           build_page(plotter).encode('utf-8'))
            elif u.path == '/plot.png':
                self._send(200, 'image/png', plotter.render_png())
            elif u.path == '/api/status':
                self._json(plotter.status(ctx['pkt_n']))
            elif u.path == '/api/fd':
                plotter.set_freq_domain(q.get('on', ['0'])[0] not in ('0', 'false'))
                self._json({'ok': True, 'freq_domain': plotter._freq_domain})
            else:
                self._send(404, 'text/plain', b'not found')

        def do_POST(self):
            u = urlparse(self.path)
            if u.path != '/api/config':
                self._send(404, 'text/plain', b'not found')
                return
            n = int(self.headers.get('Content-Length') or 0)
            q = parse_qs(self.rfile.read(n).decode('utf-8', 'replace'))
            g = lambda k, d: q.get(k, [d])[0]
            msg = plotter.send_config(
                cfg_sock, g('freq', plotter.freq_mhz),
                [g(f'att{i}',  plotter.tx_att[i])  for i in range(4)],
                [g(f'gain{i}', plotter.rx_gain[i]) for i in range(4)])
            self._json({'ok': True, 'msg': msg})
    return H


class _Server(ThreadingHTTPServer):
    daemon_threads     = True
    # default is 5; a 1 Hz page issues 2 requests per tick, several tabs at once
    # plus a flaky link can outrun that and get connections refused
    request_queue_size = 32
    allow_reuse_address = True


def _local_ips():
    """Addresses a *remote* browser could use.  Binding 0.0.0.0 listens on all
    of them, but printing 127.0.0.1 would be useless from another machine."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except socket.gaierror:
        pass
    try:                       # pick the default-route source IP (sends nothing)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 53)); ips.add(s.getsockname()[0]); s.close()
    except OSError:
        pass
    ips = {i for i in ips if not i.startswith('127.')}
    return sorted(ips) + ['127.0.0.1']


def _pin(cpu):
    try: os.sched_setaffinity(0, {cpu})
    except OSError as e: print(f"[WARN] cannot pin to cpu{cpu}: {e}")


def _on_term(signum, frame):
    """pkill / systemd stop send SIGTERM, which Python answers by killing the
    process outright — the finally block, and with it the HTTP shutdown and the
    packet stats, would never run.  Re-route it through the Ctrl-C path."""
    raise KeyboardInterrupt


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
    p.add_argument('--http-host', default='127.0.0.1',
                   help='listen address; 0.0.0.0 exposes it to the LAN')
    p.add_argument('--http-port', type=int, default=8888)
    a = p.parse_args()

    if a.mode == 'sweep' and a.freqs not in (10, 20):
        print(f"Warning: --freqs should be 10 or 20, got {a.freqs}")
    if a.mode == 'antenna' and not (1 <= a.ants <= 4):
        print(f"Warning: --ants should be 1-4, got {a.ants}")

    signal.signal(signal.SIGTERM, _on_term)

    print(f"[MODE] {a.mode}  freqs={a.freqs}  ants={a.ants}")

    rx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx_sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    rx_sock.bind(('0.0.0.0', a.port)); rx_sock.setblocking(False)
    cfg_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    actual_buf = rx_sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
    print(f"[RX] port {a.port}  buf={actual_buf//1024}KB"); sys.stdout.flush()

    plotter = Plotter(a.disp_samps, a.mode, a.freqs, a.ants)
    plotter.render_png()          # warm up Agg / font cache before serving

    ctx = {'pkt_n': 0}
    httpd = _Server((a.http_host, a.http_port),
                    make_handler(plotter, cfg_sock, ctx))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    wildcard = a.http_host in ('0.0.0.0', '')
    shown = 'localhost' if wildcard or a.http_host == '127.0.0.1' else a.http_host
    print(f"[WEB] 浏览器打开 http://{shown}:{a.http_port}"
          f"   (自动刷新 {REFRESH_MS}ms)")
    if wildcard:
        for h in _local_ips():
            if not h.startswith('127.'):
                print(f"[WEB]   内网直连亦可: http://{h}:{a.http_port}")
    print(f"[WEB] 远程 SSH 请用隧道: "
          f"ssh -N -L {a.http_port}:localhost:{a.http_port} <user>@<host>")
    sys.stdout.flush()

    # ── UDP receiver thread (independent from rendering) ────────────────
    pkt_deq = deque(maxlen=5000)
    stop_evt = threading.Event()

    def _recv_thread():
        _pin(9)
        while not stop_evt.is_set():
            ready, _, _ = select.select([rx_sock], [], [], 0.1)
            if not ready:
                continue
            try: raw = rx_sock.recv(65536)
            except OSError: continue
            if raw:
                pkt_deq.append(raw)

    recv_t = threading.Thread(target=_recv_thread, daemon=True)
    recv_t.start()

    _pin(8)

    pkt_n = 0
    try:
        while True:
            # drain all queued packets first
            while pkt_deq:
                raw = pkt_deq.popleft()

                if len(raw) >= CFG_SZ and \
                   struct.unpack_from('<I', raw)[0] == MAGIC_HWSTAT:
                    _, ft, fr, ta0, ta1, ta2, ta3, \
                       rg0, rg1, rg2, rg3 = struct.unpack_from(CFG_FMT, raw)
                    plotter.update_status(ft, fr,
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
                        plotter.push_i(fi, ai, freq_hz, i16)
                        pkt_n += 1
                        ctx['pkt_n'] = pkt_n

            if pkt_deq:
                continue
            time.sleep(0.005)

    except KeyboardInterrupt:
        pass
    finally:
        stop_evt.set()
        httpd.shutdown()          # 停 serve_forever 循环
        httpd.server_close()      # 关监听 socket，立刻释放端口
        recv_t.join(timeout=1)
        rx_sock.close(); cfg_sock.close(); plt.close('all')
        print(f"[WEB] HTTP server closed (port {a.http_port} released)")
        print(f"\n=== FINAL STATS (total pkts: {pkt_n}) ===")
        for si in range(plotter._n_slots):
            if plotter.mode == 'sweep':
                f_mhz = (plotter.freq0 + si * STEP_HZ) / 1e6
                label = f'{f_mhz:.0f} MHz'
            else:
                label = f'Ant {si}'
            print(f"  {label:12s}:  {plotter._pkt_cnt[si]:6d} pkts")
        print("done."); sys.stdout.flush()

if __name__ == '__main__': main()
