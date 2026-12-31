"""Fast movement, zooming and shaking from dense optical flow."""
from collections import deque

import cv2
import numpy as np

from .common import event, merge


class MotionDetector:
    def __init__(self, cfg):
        self.cfg = cfg
        self.dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_ULTRAFAST)
        self.prev = None
        self.win = deque()
        self.spans = []
        self.trace = None
        self.flow = None       # latest flow in frame widths per second, for split.py

    def update(self, t, rgb, is_cut_near=False):
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        self.flow = None
        if self.prev is None or not 0 < t - self.prev[0] < 0.25:
            self.prev = (t, gray)
            self.win.clear()
            return
        t0, g0 = self.prev
        self.prev = (t, gray)
        mean0, mean1 = float(g0.mean()), float(gray.mean())
        if abs(mean1 - mean0) > 12:                 # flash or hard cut: flow is meaningless
            return
        f = self.dis.calc(g0, gray, None)
        h, w = gray.shape
        # Reject frames where the flow does not explain the change (hard cuts).
        gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        warped = cv2.remap(gray, gx + f[..., 0], gy + f[..., 1], cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REPLICATE)
        if float(cv2.absdiff(warped, g0).mean()) > 20:
            return
        dt = t - t0
        f = f / (w * dt)
        self.flow = f
        x = (gx - w / 2) / w
        y = (gy - h / 2) / w
        zoom = float((f[..., 0] * x + f[..., 1] * y).sum() / (x * x + y * y).sum())
        dx, dy = float(np.median(f[..., 0])), float(np.median(f[..., 1]))
        speed = float(np.linalg.norm(f, axis=2).mean())
        self.win.append((t, speed, zoom, dx, dy))
        while self.win[0][0] < t - 0.5:
            self.win.popleft()
        if len(self.win) < 5:
            return
        a = np.array(self.win)
        span = max(a[-1, 0] - a[0, 0], 0.2)
        sp, zo = a[:, 1].mean(), np.abs(a[:, 2]).mean()
        rev = 0.0
        for col in (3, 4):
            v = a[:, col]
            v = v[np.abs(v) > 0.12]                 # ignore tiny jitter
            rev = max(rev, float((np.diff(np.sign(v)) != 0).sum()) / span)
        c = self.cfg
        sev = max(sp / c["speed"], zo / c["zoom"], rev / c["shake"])
        if self.trace is not None:
            self.trace.append((t, {"speed": sp, "zoom": zo, "shake": rev}))
        if sev >= 1:
            self.spans.append((a[0, 0], t, sev))
            if len(self.spans) > 60:
                self.spans = [tuple(s) for s in merge(self.spans, 0.6)]

    def events(self):
        return [event("motion", s - 0.2, e + 0.3, v)
                for s, e, v in merge(self.spans, 0.8) if e - s >= 0.35]
