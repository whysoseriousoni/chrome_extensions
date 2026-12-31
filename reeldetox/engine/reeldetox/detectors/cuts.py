"""Scene cuts. Uses normalised structure, so a brightness flash is not a cut."""
import cv2
import numpy as np

from .common import event, merge


def _signature(rgb):
    small = cv2.resize(rgb, (18, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    g = small.mean(axis=2)
    flat = g.std() < 4.0
    n = (g - g.mean()) / (g.std() + 1e-3)
    chroma = small / (small.sum(axis=2, keepdims=True) + 30.0)
    hist = np.concatenate([np.histogram(chroma[..., c], 16, (0, 1))[0] for c in (0, 1)])
    return n, hist / (2.0 * g.size), flat


def _similar(a, b):
    return float((a[0] * b[0]).mean())


class CutDetector:
    def __init__(self, cfg):
        self.count, self.window = cfg["count"], cfg["window"]
        self.cuts = []
        self.buf = []          # recent non-flat frames as (t, signature)
        self.first = self.last = None
        self.trace = None

    def update(self, t, rgb):
        self.first = t if self.first is None else self.first
        self.last = t
        sig = _signature(rgb)
        if sig[2]:
            return
        self.buf.append((t, sig))
        if len(self.buf) < 4:
            return
        (_, a0), (_, a1), (tc, b0), (_, b1) = self.buf[-4:]
        self.buf = self.buf[-18:]
        jump = max(_similar(a1, b0), _similar(a1, b1))
        steady = min(_similar(a0, a1), _similar(b0, b1))
        colour = float(np.abs(a1[1] - b0[1]).sum())
        is_cut = steady > 0.75 and (jump < 0.45 or (jump < 0.7 and colour > 0.5)) and steady - jump > 0.3
        if is_cut and any(_similar(s, b0) > 0.85 for bt, s in self.buf[:-4] if tc - bt < 0.6):
            return                              # back to a picture just seen: flicker
        if is_cut and (not self.cuts or tc - self.cuts[-1] > 0.15):
            self.cuts.append(tc)
            if self.trace is not None:
                self.trace.append((tc, {"count": sum(1 for x in self.cuts if x > tc - self.window)}))

    def per_minute(self):
        if self.first is None or self.last - self.first < 1:
            return 0.0
        return 60.0 * len(self.cuts) / (self.last - self.first)

    def events(self):
        c, n, spans = self.cuts, int(self.count), []
        for i in range(len(c) - n + 1):
            if c[i + n - 1] - c[i] <= self.window:
                inside = sum(1 for x in c if c[i] <= x <= c[i] + self.window)
                spans.append((c[i], c[i + n - 1], inside / n))
        return [event("cuts", s - 0.1, e + 0.6, v,
                      times=[round(x, 3) for x in c if s <= x <= e])
                for s, e, v in merge(spans, 0.5)]
