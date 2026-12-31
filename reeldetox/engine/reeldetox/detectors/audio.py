"""High-pitched tones, screeching, sudden loudness, clicks and ticks."""
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from ..decoder import AUDIO_RATE as SR
from .common import event, merge

HOP = 480          # 10 ms
NFFT = 2048
SUB = 120          # 2.5 ms, for roughness
_WIN = np.hanning(NFFT).astype(np.float32)
_SW = np.hanning(480).astype(np.float32)
_F = np.fft.rfftfreq(NFFT, 1 / SR)
_SF = np.fft.rfftfreq(480, 1 / SR)


# High-pass at 2 kHz: clicks stand out there, voices mostly do not.
_n = np.arange(-48, 49)
_lp = np.sinc(2 * 2000 / SR * _n) * np.hanning(97)
_HP = -_lp / _lp.sum()
_HP[48] += 1
QUIET = -34.0      # after silence, ordinary speech must not count as sudden
EDGE = 300         # ms of context a click needs on each side


def click_features(x):
    """Per millisecond: level, rise, fall, how far it stands out, width, is-peak."""
    m = len(x) // 48
    y = np.convolve(x, _HP, "same")[:m * 48].reshape(m, 48)
    h = 10 * np.log10((y ** 2).mean(axis=1) + 1e-12)
    out = np.full((m, 6), -99.0)
    # Only local peaks matter, which keeps this cheap.
    pad = np.pad(h, EDGE, constant_values=-90)
    peak = h >= sliding_window_view(pad[EDGE - 12:m + EDGE + 12], 25).max(axis=1)
    idx = np.flatnonzero(peak & (h > -60))
    if len(idx):
        w, c = sliding_window_view(pad, 2 * EDGE + 1)[idx], EDGE
        out[idx, 0] = h[idx]
        out[idx, 1] = h[idx] - np.median(w[:, c - 30:c - 3], axis=1)
        out[idx, 2] = h[idx] - np.median(w[:, c + 15:c + 45], axis=1)
        out[idx, 3] = h[idx] - np.percentile(w, 88, axis=1)
        out[idx, 4] = (w[:, c - 25:c + 26] >= h[idx, None] - 10).sum(axis=1)
        # A voice is a train of pulses a few ms apart. A click stands alone.
        around = w[:, c - 60:c + 61] >= h[idx, None] - 8
        around[:, 60 - 12:60 + 13] = False
        out[idx[around.sum(axis=1) > 3], 4] = 99
        out[idx, 5] = 1
    return out


def _db(p):
    return 10 * np.log10(p + 1e-12)


def _runs(mask, t0, min_frames, value, bridge=4):
    """Turn a boolean track (10 ms steps) into (start, end, severity) spans."""
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    parts = np.split(idx, np.flatnonzero(np.diff(idx) > bridge) + 1)
    return [(t0 + p[0] * 0.01, t0 + (p[-1] + 1) * 0.01, float(value[p].max()))
            for p in parts if len(p) >= min_frames]


class AudioDetector:
    """Buffers samples and analyses them in blocks, keeping 2 s of history."""
    BLOCK = SR // 2
    HISTORY = 2 * SR

    KINDS = ("pitch", "screech", "loudness", "click")

    def __init__(self, cfg, only=None):
        self.cfg = cfg
        self.only = only or self.KINDS
        self.trace = None              # set to [] to record measurements for review.py
        self.clicks = []               # (time, how far above the limit)
        self.clicks_to = 0.0
        self.past = np.zeros(0)        # levels already left behind, newest last
        self.t0 = None                 # time of buf[0]
        self.buf = np.zeros(0, np.float32)
        self.done = 0                  # samples of buf already analysed
        self.spans = {k: [] for k in ("pitch", "screech", "loudness")}
        self.until = 0.0

    def update(self, t, x):
        if self.t0 is None:
            self.t0 = t or 0.0
        elif t is not None and abs(self.t0 + len(self.buf) / SR - t) > 0.15:
            self.flush()               # seek or gap
            self.t0, self.buf, self.done = t, np.zeros(0, np.float32), 0
        self.buf = np.concatenate([self.buf, x])
        while len(self.buf) - self.done >= self.BLOCK + NFFT:
            self._analyse(self.done + self.BLOCK)

    def flush(self):
        if len(self.buf) - self.done > HOP * 5:
            pad = np.zeros(NFFT, np.float32)
            n = len(self.buf)
            self.buf = np.concatenate([self.buf, pad])
            self._analyse(n, final=True)
            self.buf = self.buf[:max(0, len(self.buf) - NFFT)]

    def _analyse(self, end, final=False):
        x, t0 = self.buf[:end + NFFT], self.t0
        if "click" in self.only:
            self._clicks(x[:end], t0, final)
        drop = max(0, end - self.HISTORY) // HOP * HOP
        if set(self.only) - {"click"}:
            lvl = self._bands(x, t0, end)
            self.past = np.concatenate([self.past, lvl[:drop // HOP]])[-1000:]
        self.until = t0 + end / SR - (0 if final else EDGE / 1000)
        self.buf, self.done, self.t0 = self.buf[drop:], end - drop, t0 + drop / SR

    def _clicks(self, x, t0, final):
        k = self.cfg["click"]
        f = click_features(x)
        t = t0 + np.arange(len(f)) / 1000
        upto = t0 + len(x) / SR - (0 if final else EDGE / 1000)
        new = (t >= self.clicks_to) & (t < upto) & (f[:, 5] > 0)
        self.clicks_to = max(self.clicks_to, upto)
        ok = new & (f[:, 1] >= k["rise_db"]) & (f[:, 2] >= 0.75 * k["rise_db"]) \
            & (f[:, 3] >= k["stand_out_db"]) & (f[:, 4] <= k["max_ms"]) & (f[:, 0] >= -52)
        self.clicks += [(float(t[i]), float(f[i, 1] / k["rise_db"])) for i in np.flatnonzero(ok)]
        if self.trace is not None:
            for i in np.flatnonzero(new & (f[:, 1] > 6)):
                self.trace.append((float(t[i]), {"rise_db": min(f[i, 1], f[i, 2] / 0.75),
                                                 "stand_out_db": f[i, 3], "max_ms": f[i, 4]}))

    def _note(self, t0, new_from, **series):
        if self.trace is not None:
            n = len(next(iter(series.values())))
            for i in range(max(0, new_from), n, 2):
                self.trace.append((t0 + i * 0.01, {k: float(v[i]) for k, v in series.items()}))

    def _bands(self, x, t0, end):
        n = max(1, end // HOP)
        fresh = self.done // HOP
        starts = np.arange(n) * HOP
        frames = np.lib.stride_tricks.sliding_window_view(x, NFFT)[starts]
        spec = np.abs(np.fft.rfft(frames * _WIN, axis=1)) ** 2 / (_WIN.sum() / 2) ** 2 / 2
        # Parseval-scaled band powers
        power = spec * (_WIN.sum() ** 2 / (NFFT * (_WIN ** 2).sum()))
        total = power[:, 1:].sum(axis=1) + 1e-12
        # Level over 50 ms
        c = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
        w = 2400
        lvl = _db((c[np.minimum(starts + w, len(c) - 1)] - c[starts]) / w)

        # --- sudden loudness: compare with the louder parts of the previous 1.5 s,
        # and with the last 10 s so that a voice returning after a pause is not a spike.
        k = self.cfg["loudness"]
        full = np.concatenate([self.past, lvl])
        o = len(self.past)
        jump, hot, i = np.zeros(n), np.zeros(n, bool), 40
        while i < n:
            j = o + i
            base = max(np.percentile(full[max(0, j - 150):j - 3], 80),
                       np.percentile(full[max(0, j - 1000):j - 3], 95) - 5.0, QUIET)
            jump[i] = lvl[i] - base
            if jump[i] < k["jump_db"] or lvl[i] < k["floor_dbfs"]:
                i += 1
                continue
            # Judge the whole burst against the level before it, for up to 1.5 s.
            # Anything longer is a new normal level rather than a spike.
            first = i
            while i < n and i - first < 150 and lvl[i] - base >= k["jump_db"] / 2:
                hot[i], jump[i] = True, lvl[i] - base
                i += 1
        self._note(t0, fresh, jump_db=jump, floor_dbfs=lvl)
        self._add("loudness", _runs(hot, t0, 3, jump / k["jump_db"]), t0)

        # --- high-pitched tone: a narrow peak above 3 kHz that dominates
        k = self.cfg["pitch"]
        band = (_F >= 3000) & (_F <= 16000)
        pb = power[:, band]
        peak = pb.max(axis=1)
        prom = _db(peak) - _db(np.median(pb, axis=1))
        share = pb.sum(axis=1) / total
        tone = (prom >= k["prominence_db"]) & (peak / (pb.sum(axis=1) + 1e-12) > 0.2) \
            & (share > 0.3) & (_db(pb.sum(axis=1)) > -42)
        self._note(t0, fresh, prominence_db=np.where(share > 0.3, prom, 0))
        self._add("pitch", _runs(tone, t0, k["min_ms"] // 10, share / 0.3), t0)

        # --- screech: loud 2-8 kHz energy that is rough, clipped or noisy
        k = self.cfg["screech"]
        band = (_F >= 2000) & (_F <= 8000)
        hb = power[:, band]
        hs = hb.sum(axis=1)
        hshare = hs / total
        flat = np.exp(np.log(hb + 1e-12).mean(axis=1)) / (hb.mean(axis=1) + 1e-12)
        clip = np.lib.stride_tricks.sliding_window_view(np.abs(x) > 0.985, NFFT)[starts].mean(axis=1)
        rough = self._roughness(x, n)
        harsh = (rough > 0.3) | (clip > 0.01) | (flat > 0.25)
        scr = (hshare >= k["share"]) & (_db(hs) > -32) & harsh
        self._note(t0, fresh, share=np.where(harsh & (_db(hs) > -32), hshare, 0))
        self._add("screech", _runs(scr, t0, k["min_ms"] // 10, hshare / k["share"]), t0)
        return lvl

    @staticmethod
    def _roughness(x, n):
        """Share of 30-150 Hz fluctuation in the 2-8 kHz envelope (100 ms)."""
        fr = np.lib.stride_tricks.sliding_window_view(x, 480)[::SUB]
        s = np.abs(np.fft.rfft(fr * _SW, axis=1))
        env = s[:, (_SF >= 2000) & (_SF <= 8000)].mean(axis=1)
        need = n * 4 + 40
        if len(env) < need:
            env = np.pad(env, (0, need - len(env)), mode="edge")
        w = np.lib.stride_tricks.sliding_window_view(env, 40)[::4][:n]
        m = np.abs(np.fft.rfft(w - w.mean(axis=1, keepdims=True), axis=1)) / 20
        f = np.fft.rfftfreq(40, SUB / SR)
        return np.sqrt((m[:, (f >= 30) & (f <= 150)] ** 2).sum(axis=1)) / (w.mean(axis=1) + 1e-6)

    def _add(self, kind, spans, _):
        self.spans[kind] += spans
        self.spans[kind] = [tuple(s) for s in merge(self.spans[kind], 0.03)]

    def events(self):
        pre = {"pitch": 0.05, "screech": 0.05, "loudness": 0.08}
        gap = {"pitch": 0.3, "screech": 0.3, "loudness": 0.4}
        out = [event(k, s - pre[k], e + 0.12, v)
               for k in self.spans if k in self.only for s, e, v in merge(self.spans[k], gap[k])]
        return out + self._click_events()

    def _click_events(self):
        c, need = self.clicks, self.cfg["click"]["repeats"]
        t = np.array([x for x, _ in c])
        # "repeats": only act on clicks that come in groups within 5 seconds.
        keep = [x for x in c if need <= 1 or ((t > x[0] - 5) & (t < x[0] + 5)).sum() >= need]
        spans = merge([(x, x, v) for x, v in keep], 0.25)
        return [event("click", s - 0.02, e + 0.03, v,
                      times=[round(x, 3) for x, _ in keep if s <= x <= e]) for s, e, v in spans]
