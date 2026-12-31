"""Flashing, measured per region rather than on whole-frame brightness.

Follows the WCAG 2.x definitions: a flash is a pair of opposing changes in
relative luminance of 0.1 or more where the darker image is below 0.8, or a pair
of opposing saturated-red changes. Area is judged inside a 341x256 px block.
"""
from collections import deque

import cv2
import numpy as np

from .common import event, merge

_LUT = np.array([(v / 12.92) if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                 for v in np.arange(256) / 255.0], np.float32)
GRID_W = 24


class _Swings:
    """Per-cell peak/valley tracker that reports each opposing transition."""

    def __init__(self, shape, step, dark_limit=None):
        self.ext = None
        self.dir = np.zeros(shape, np.int8)
        self.step, self.dark = step, dark_limit

    def update(self, x):
        if self.ext is None:
            self.ext = x.copy()
            return np.zeros(x.shape, bool)
        up = x - self.ext >= self.step
        down = self.ext - x >= self.step
        if self.dark is not None:
            up &= self.ext < self.dark
            down &= x < self.dark
        fired = (up & (self.dir <= 0)) | (down & (self.dir >= 0))
        follow = ((self.dir > 0) & (x > self.ext)) | ((self.dir < 0) & (x < self.ext))
        self.dir = np.where(up & fired, 1, np.where(down & fired, -1, self.dir)).astype(np.int8)
        self.ext = np.where(fired | follow, x, self.ext)
        # With no direction yet, drift slowly so a gentle fade is not a transition.
        idle = (self.dir == 0) & ~fired
        self.ext = np.where(idle, 0.9 * self.ext + 0.1 * x, self.ext)
        return fired


class FlashDetector:
    def __init__(self, cfg, display_height=800):
        self.limit = cfg["max_per_second"]
        self.area = cfg["area"]
        self.disp_h = display_height
        self.grid = None
        self.spans = []
        self.peak = 0.0
        self.trace = None

    def _setup(self, h, w):
        gh = max(8, round(GRID_W * h / w))
        self.grid = (gh, GRID_W)
        disp_w = self.disp_h * w / h
        self.kernel = (max(1, min(GRID_W, round(GRID_W * 341 / disp_w))),
                       max(1, min(gh, round(gh * 256 / self.disp_h))))
        self.lum = _Swings(self.grid, 0.1, 0.8)
        self.red = _Swings(self.grid, 20.0)
        self.hist = {"lum": deque(), "red": deque()}

    def update(self, t, rgb):
        if self.grid is None:
            self._setup(*rgb.shape[:2])
        lin = cv2.resize(_LUT[rgb], self.grid[::-1], interpolation=cv2.INTER_AREA)
        # Judge patches of about 1/8 of the width, so moving fine texture is not "flashing".
        lin = cv2.blur(lin, (3, 3))
        r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
        lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
        total = r + g + b + 1e-6
        saturated = (r / total >= 0.8)
        red = np.where(saturated, np.maximum(0, (r - g - b) * 320), 0).astype(np.float32)
        for name, fired in (("lum", self.lum.update(lum)), ("red", self.red.update(red))):
            q = self.hist[name]
            if fired.any():
                q.append((t, fired))
            while q and q[0][0] <= t - 1.0:
                q.popleft()
            if self.trace is not None and q:
                n = np.sum([f for _, f in q], axis=0)
                best = {"max_per_second": 0.0, "area": 0.0}
                if n.max() > 1:
                    a = cv2.blur((n > 2 * self.limit).astype(np.float32), self.kernel, borderType=cv2.BORDER_CONSTANT).max()
                    best = {"max_per_second": float(n.max()) / 2, "area": float(a)}
                self.trace.append((t, best))
            if len(q) <= 2 * self.limit:
                continue
            count = np.sum([f for _, f in q], axis=0)
            over = (count > 2 * self.limit).astype(np.float32)
            share = cv2.blur(over, self.kernel, borderType=cv2.BORDER_CONSTANT).max()
            if share >= self.area:
                rate = float(count.max()) / 2
                self.peak = max(self.peak, rate)
                self.spans.append((q[0][0], q[-1][0], rate / max(1, self.limit)))
        if len(self.spans) > 60:
            self.spans = [tuple(s) for s in merge(self.spans, 0.5)]

    def events(self):
        return [event("flash", s - 0.15, e + 0.35, v) for s, e, v in merge(self.spans, 0.7)]
