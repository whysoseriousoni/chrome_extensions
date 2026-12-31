"""Decode reel chunks. Video uses NVDEC (Nvidia) when it works, else the CPU."""
import io
import logging
import threading

import av
import numpy as np

log = logging.getLogger("reeldetox")
AUDIO_RATE = 48000
_gpu_slots = threading.BoundedSemaphore(4)     # each GPU decoder costs video memory
_gpu_state = {"ok": None, "reason": "not tried yet"}


def gpu_status():
    return dict(_gpu_state)


def disable_gpu(reason):
    if _gpu_state["ok"] is not False:
        log.warning("GPU decode unavailable, using CPU: %s", reason)
    _gpu_state.update(ok=False, reason=str(reason))


def _open(data, whole=False):
    # Chrome ignores edit lists for streamed chunks but honours them for plain files.
    return av.open(io.BytesIO(data), options={} if whole else {"ignore_editlist": "1"})


def _video_context(stream, use_gpu):
    src = stream.codec_context
    kwargs = {}
    if use_gpu:
        from av.codec.hwaccel import HWAccel
        kwargs["hwaccel"] = HWAccel(device_type="cuda", allow_software_fallback=False)
    # Pick the plain decoder by name; hwaccel hooks into FFmpeg's native decoders.
    name = src.name
    if use_gpu and name == "libdav1d":
        name = "av1"
    elif use_gpu and name.startswith("libvpx"):
        name = "vp9"
    ctx = av.CodecContext.create(name, "r", **kwargs)
    ctx.extradata = src.extradata
    ctx.width, ctx.height = src.width, src.height
    if not use_gpu:
        ctx.thread_type = "AUTO"
    return ctx


class VideoTrack:
    """Yields (time_seconds, rgb uint8 array) with the long side shrunk."""

    def __init__(self, long_side=160, gpu=True):
        self.long_side = long_side
        self.want_gpu = gpu
        self.init = None
        self.ctx = None
        self.tb = None
        self.info = {}
        self.has_slot = False

    def set_init(self, data):
        self.release()
        self.init = data

    def release(self):
        self.ctx = None
        if self.has_slot:
            self.has_slot = False
            _gpu_slots.release()

    __del__ = release

    def _convert(self, frame):
        w, h = frame.width, frame.height
        s = self.long_side / max(w, h)
        tw, th = max(16, round(w * s / 2) * 2), max(16, round(h * s / 2) * 2)
        rgb = frame.reformat(width=tw, height=th, format="rgb24",
                             interpolation="AREA").to_ndarray()
        return float(frame.pts * self.tb), rgb

    def _packets(self, frag, whole):
        c = _open(self.init + frag if whole is None else whole, whole is not None)
        try:
            stream = c.streams.video[0]
            self.tb = stream.time_base
            return stream, [p for p in c.demux(stream) if p.size]
        finally:
            self._keep = c   # packets reference the container

    def decode(self, frag=b"", whole=None):
        stream, packets = self._packets(frag, whole)
        if self.ctx is None:
            use_gpu = self.want_gpu and _gpu_state["ok"] is not False
            if use_gpu:         # when all slots are busy, this reel uses the CPU
                use_gpu = self.has_slot = _gpu_slots.acquire(blocking=False)
            if use_gpu and _gpu_state["ok"] is None:
                # Prove the GPU works on this data before trusting it.
                try:
                    probe = _video_context(stream, True)
                    got = []
                    for p in packets[:12]:
                        got += probe.decode(p)
                    if not got:
                        got += probe.decode(None)
                    self._convert(got[0])
                    _gpu_state.update(ok=True, reason="NVDEC")
                except Exception as e:      # driver, codec or build problem
                    disable_gpu(e)
                    self.release()
                    use_gpu = False
                probe = got = None
                stream, packets = self._packets(frag, whole)
            self.ctx = _video_context(stream, use_gpu)
            cc = stream.codec_context
            self.info = {"codec": cc.name, "width": cc.width, "height": cc.height,
                         "decoder": "gpu" if use_gpu else "cpu"}
        for p in packets:
            try:
                frames = self.ctx.decode(p)
            except av.error.InvalidDataError:
                continue
            for f in frames:
                if f.pts is not None:
                    yield self._convert(f)

    def flush(self):
        if self.ctx is None:
            return
        try:
            frames = self.ctx.decode(None)
        except (av.error.EOFError, av.error.InvalidDataError):
            frames = []
        for f in frames:
            if f.pts is not None:
                yield self._convert(f)
        self.release()


class AudioTrack:
    """Yields (time_seconds, mono float32 samples at 48 kHz)."""

    def __init__(self):
        self.init = None
        self.ctx = None
        self.info = {}

    def set_init(self, data):
        self.init, self.ctx = data, None

    def decode(self, frag=b"", whole=None):
        c = _open(self.init + frag if whole is None else whole, whole is not None)
        if not c.streams.audio:
            return
        stream = c.streams.audio[0]
        tb = stream.time_base
        if self.ctx is None:
            src = stream.codec_context
            self.ctx = av.CodecContext.create(src.name, "r")
            self.ctx.extradata = src.extradata
            self.ctx.sample_rate = src.sample_rate
            self.ctx.layout = src.layout
            self.resampler = av.AudioResampler("flt", "mono", AUDIO_RATE)
            self.info = {"codec": src.name, "rate": src.sample_rate}
        for p in c.demux(stream):
            if not p.size:
                continue
            try:
                frames = self.ctx.decode(p)
            except av.error.InvalidDataError:
                continue
            for f in frames:
                t = float(f.pts * tb) if f.pts is not None else None
                f.pts = None
                for r in self.resampler.resample(f):
                    x = r.to_ndarray().reshape(-1).astype(np.float32)
                    if len(x):
                        yield t, x

    def flush(self):
        return iter(())
