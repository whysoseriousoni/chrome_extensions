"""Stacked or side-by-side videos (e.g. gameplay under a talking head).

Two things must hold: a hard edge that stays on the same line, and separate
movement on both sides. A caption bar or table edge fails the second test.
"""
from collections import deque

import numpy as np

from .common import event

WINDOW = 1.5


class SplitDetector:
    def __init__(self, cfg, classifier=None, min_probability=0.55):
        self.seam = cfg["seam"]
        self.classifier, self.min_p = classifier, min_probability
        self.q = deque()
        self.found = []        # dicts: axis, pos, start, end, votes, activity
        self.sampled = -10.0
        self.trace = None

    @staticmethod
    def _edges(rgb, axis):
        x = rgb.astype(np.int16)
        if axis == "x":
            x = x.transpose(1, 0, 2)
        d = np.abs(x[2:] - x[:-2]).max(axis=2)      # row y+1 lies between y and y+2
        return (d > 28).mean(axis=1)

    def update(self, t, rgb, flow):
        mag = None if flow is None else np.linalg.norm(flow, axis=2)
        self.q.append((t, self._edges(rgb, "y"), self._edges(rgb, "x"), mag))
        while self.q[0][0] < t - WINDOW:
            self.q.popleft()
        if self.q[-1][0] - self.q[0][0] < WINDOW * 0.85:
            return
        best = None
        for axis, idx in (("y", 1), ("x", 2)):
            edge = np.array([e[idx] for e in self.q])
            persist = np.percentile(edge, 20, axis=0)
            n = len(persist)
            lo, hi = int(n * 0.25), int(n * 0.75)
            k = lo + int(np.argmax(persist[lo:hi]))
            score = float(persist[k])
            if self.trace is not None:
                self.trace.append((t, {"seam": score}))
            if score >= self.seam and score > 2.0 * float(np.median(persist)) + 0.1:
                if best is None or score > best[1]:
                    best = (axis, score, (k + 1.5) / (n + 2))
        if best is None:
            return
        axis, _, pos = best
        a, b = [], []
        for *_, m in self.q:
            if m is None:
                continue
            m = m if axis == "y" else m.T
            c, pad = int(pos * m.shape[0]), 3
            a.append(float(m[:c - pad].mean()))
            b.append(float(m[c + pad:].mean()))
        if len(a) < 8:
            return
        ma, mb = np.mean(a), np.mean(b)
        if min(ma, mb) < 0.012:                     # one side is still: not two videos
            return
        corr = float(np.corrcoef(a, b)[0, 1]) if np.std(a) > 1e-6 and np.std(b) > 1e-6 else 0.0
        if corr > 0.85 and max(ma, mb) / min(ma, mb) < 1.5:
            return                                  # both sides move as one camera
        cur = self.found[-1] if self.found else None
        if not cur or cur["axis"] != axis or abs(cur["pos"] - pos) > 0.04 or t - cur["end"] > 1.5:
            cur = {"axis": axis, "pos": pos, "start": self.q[0][0], "end": t,
                   "act": [0.0, 0.0], "votes": [0.0, 0.0], "n": 0}
            self.found.append(cur)
            self.sampled = -10.0
        cur["end"] = t
        cur["act"][0] += ma
        cur["act"][1] += mb
        if self.classifier and cur["n"] < 4 and t - self.sampled > 0.7:
            self.sampled = t
            x = rgb if axis == "y" else rgb.transpose(1, 0, 2)
            c = int(pos * x.shape[0])
            halves = [x[:c], x[c:]]
            if axis == "x":
                halves = [h.transpose(1, 0, 2) for h in halves]
            for i, p in enumerate(self.classifier(halves)):
                cur["votes"][i] += p
            cur["n"] += 1

    def events(self):
        out = []
        for f in self.found:
            if f["end"] - f["start"] < 1.2:
                continue
            a, b = f["act"]
            how = "movement"
            side = 0 if a > 1.6 * b else 1          # busier side, else the lower/right one
            if f["n"]:
                p = [v / f["n"] for v in f["votes"]]
                how = "model"
                if max(p) < self.min_p:
                    continue                        # neither half looks like filler footage
                side = int(p[1] >= p[0])
            pos = round(f["pos"], 4)
            region = [0.0, pos] if side == 0 else [pos, 1.0]
            out.append(event("split", f["start"], f["end"] + 0.4, 1.0,
                             axis=f["axis"], region=region, chosen_by=how))
        return out
