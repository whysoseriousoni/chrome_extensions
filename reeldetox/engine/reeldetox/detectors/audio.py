"""High-pitched tones, screeching and sudden loudness."""
import numpy as np

from ..decoder import AUDIO_RATE as SR
from .common import event, merge

HOP = 480          # 10 ms
NFFT = 2048
SUB = 120          # 2.5 ms, for roughness
_WIN = np.hanning(NFFT).astype(np.float32)
_SW = np.hanning(480).astype(np.float32)
_F = np.fft.rfftfreq(NFFT, 1 / SR)
_SF = np.fft.rfftfreq(480, 1 / SR)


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

    def __init__(self, cfg):
        self.cfg = cfg
        self.t0 = None                 # time of buf[0]
        self.buf = np.zeros(0, np.float32)
        self.done = 0                  # samples of buf already analysed
        self.spans = {"pitch": [], "screech": [], "loudness": []}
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
            self._analyse(n)
            self.buf = self.buf[:max(0, len(self.buf) - NFFT)]

    def _analyse(self, end):
        x, t0 = self.buf[:end + NFFT], self.t0
        n = max(1, end // HOP)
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

        # --- sudden loudness: compare with the louder parts of the previous 1.5 s
        k = self.cfg["loudness"]
        jump, hot, i = np.zeros(n), np.zeros(n, bool), 40
        while i < n:
            base = max(np.percentile(lvl[max(0, i - 150):i - 3], 80), -40.0)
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
        self._add("screech", _runs(scr, t0, k["min_ms"] // 10, hshare / k["share"]), t0)

        self.until = t0 + end / SR
        drop = max(0, end - self.HISTORY) // HOP * HOP
        self.buf, self.done, self.t0 = self.buf[drop:], end - drop, t0 + drop / SR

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
        return [event(k, s - pre[k], e + 0.12, v)
                for k in self.spans for s, e, v in merge(self.spans[k], gap[k])]
