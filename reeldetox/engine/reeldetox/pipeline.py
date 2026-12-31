"""One Session per reel: bytes in, timed interventions out."""
import threading
import time

from .decoder import AudioTrack, VideoTrack
from .detectors.audio import AudioDetector
from .detectors.cuts import CutDetector
from .detectors.flash import FlashDetector
from .detectors.motion import MotionDetector
from .detectors.split import SplitDetector
from .fmp4 import BoxSplitter, NotMp4

OVERLOAD_KINDS = 3
OVERLOAD_WINDOW = 10.0
KEEP_BYTES = 40 * 2 ** 20      # per reel, so a marked reel can be saved and re-checked


def find_overload(events):
    """First moment when 3+ different effects occur within 10 seconds."""
    # A stray click does not count towards overload; a run of five or more does.
    events = [e for e in events if e["type"] != "click" or len(e["times"]) >= 5]
    for e in sorted(events, key=lambda e: e["start"]):
        lo, hi = e["start"], e["start"] + OVERLOAD_WINDOW
        kinds = sorted({x["type"] for x in events if x["start"] < hi and x["end"] > lo})
        if len(kinds) >= OVERLOAD_KINDS:
            return {"at": lo, "types": kinds}
    return None


class Session:
    def __init__(self, cfg, level="medium", classifier=None):
        c = cfg[level]
        self.level = level
        self.lock = threading.Lock()
        d = cfg["decode"]
        self.video = VideoTrack(d["long_side"], d["gpu"])
        self.audio = AudioTrack()
        self.flash = FlashDetector(c["flash"])
        self.cuts = CutDetector(c["cuts"])
        self.motion = MotionDetector(c["motion"])
        self.split = SplitDetector(c["split"], classifier, cfg["gameplay_model"]["min_probability"])
        self.sound = AudioDetector(c)
        self.tracks = {}
        self.v_until = self.a_until = None
        self.ended = False
        self.frames = 0
        self.busy = 0.0
        self.fed_at = time.monotonic()
        self.drained = True
        self.error = None
        self.blobs = []            # (kind, mime, offset, bytes) in arrival order
        self.kept = 0

    def _keep(self, kind, mime, offset, blob):
        self.kept += len(blob)
        if self.kept <= KEEP_BYTES:
            self.blobs.append((kind, mime, offset, blob))

    @property
    def complete_copy(self):
        return bool(self.blobs) and self.kept <= KEEP_BYTES

    def replay(self, blobs, ended=True):
        """Feed a stored copy, e.g. after thresholds changed."""
        for kind, mime, offset, blob in blobs:
            if kind == "file":
                self.feed_file(blob)
            else:
                self.feed(kind, mime, blob, offset)
        if ended:
            self.finish()
        else:
            self.drain()
        return self

    # ---- input
    def feed(self, track, mime, data, offset=0.0, abort=False, on_progress=None):
        with self.lock:
            kind = "audio" if mime.startswith("audio") else "video"
            sp = self.tracks.setdefault(track, BoxSplitter())
            if abort:
                sp.reset()
            if not data or self.error:
                return
            t0 = time.perf_counter()
            self.fed_at, self.drained = time.monotonic(), False
            try:
                for what, blob in sp.feed(data):
                    self._keep(kind, mime, offset, blob)
                    tr = self.audio if kind == "audio" else self.video
                    if what == "init":
                        tr.set_init(blob)
                    elif tr.init is not None:
                        self._run(kind, tr.decode(blob), offset, on_progress)
                        if kind == "video" and '"' in mime and "mp4a" in mime:
                            self.audio.init = self.audio.init or tr.init
                            self._run("audio", self.audio.decode(blob), offset, on_progress)
            except NotMp4 as e:
                self.error = f"not fragmented MP4: {e}"
            finally:
                self.busy += time.perf_counter() - t0

    def feed_file(self, data, on_progress=None):
        with self.lock:
            t0 = time.perf_counter()
            self._keep("file", "video/mp4", 0.0, data)
            self._run("audio", self.audio.decode(whole=data), 0.0, on_progress)
            self._run("video", self.video.decode(whole=data), 0.0, on_progress)
            self.busy += time.perf_counter() - t0
        self.finish()

    def drain(self):
        """Reel went quiet: finish what is buffered and free the GPU decoder."""
        with self.lock:
            if self.drained or self.ended:
                return False
            self._run("video", self.video.flush(), 0.0, None)
            self.sound.flush()
            self.a_until = self.sound.until if self.a_until is not None else None
            self.drained = True
            return True

    def finish(self):
        with self.lock:
            if self.ended:
                return
            self._run("video", self.video.flush(), 0.0, None)
            self.sound.flush()
            self.ended = True

    def _run(self, kind, items, offset, on_progress):
        last = time.perf_counter()
        for t, x in items:
            if kind == "audio":
                self.sound.update(None if t is None else t + offset, x)
                self.a_until = self.sound.until
            else:
                t += offset
                # Another quality level of a part we already analysed.
                if self.v_until is not None and t <= self.v_until + 1e-3:
                    continue
                self.flash.update(t, x)
                self.cuts.update(t, x)
                self.motion.update(t, x)
                self.split.update(t, x, self.motion.flow)
                self.v_until = t
                self.frames += 1
            if on_progress and time.perf_counter() - last > 0.25:
                last = time.perf_counter()
                on_progress()

    # ---- output
    def snapshot(self):
        ev = (self.flash.events() + self.cuts.events() + self.motion.events()
              + self.split.events() + self.sound.events())
        ev.sort(key=lambda e: e["start"])
        known = [u for u in (self.v_until, self.a_until) if u is not None]
        until = min(known) if known else 0.0
        if self.ended and known:
            until = 1e6
        return {"analysedUntil": round(until, 3), "ended": self.ended, "events": ev,
                "overload": find_overload(ev),
                "cutsPerMinute": round(self.cuts.per_minute(), 1),
                "peakFlashesPerSecond": round(self.flash.peak, 1),
                "stats": {"frames": self.frames, "busySeconds": round(self.busy, 2),
                          "video": self.video.info, "audio": self.audio.info,
                          "level": self.level, "error": self.error}}
