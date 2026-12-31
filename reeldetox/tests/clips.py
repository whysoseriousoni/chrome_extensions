"""Synthetic reels with known problems at known times."""
import io
from fractions import Fraction

import av
import cv2
import numpy as np

W, H, FPS, SR = 360, 640, 30, 48000


def texture(seed, w=W, h=H, scale=20, tint=None):
    r = np.random.default_rng(seed)
    small = r.integers(40, 215, (max(2, h // scale), max(2, w // scale), 3), np.uint8)
    img = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC).astype(np.float32)
    if tint is not None:
        img = img * 0.5 + np.array(tint, np.float32) * 0.5
    return np.clip(img, 0, 255).astype(np.uint8)


def pan(img, dx, dy=0, zoom=1.0):
    h, w = img.shape[:2]
    m = np.float32([[zoom, 0, dx + w / 2 * (1 - zoom)], [0, zoom, dy + h / 2 * (1 - zoom)]])
    return cv2.warpAffine(img, m, (w, h), borderMode=cv2.BORDER_REFLECT)


def calm(sec=6):
    a = texture(1)
    return [pan(a, 6 * np.sin(i / 40)) for i in range(int(sec * FPS))]


def flashing(sec=6, start=3.0, end=4.5, hz=6):
    out = calm(sec)
    for i in range(int(start * FPS), int(end * FPS)):
        if int((i / FPS - start) * hz * 2) % 2 == 0:
            out[i] = np.full_like(out[i], 250)
    return out


def small_flash(sec=6, start=2.0, end=4.0, hz=6):
    """Two neighbouring blocks swap black/white: whole-frame brightness is constant."""
    out = calm(sec)
    for i in range(int(start * FPS), int(end * FPS)):
        on = int((i / FPS - start) * hz * 2) % 2 == 0
        out[i][200:400, 20:180] = 250 if on else 5
        out[i][200:400, 180:340] = 5 if on else 250
    return out


def cuts(sec=8, every=0.6, start=2.0, end=6.0):
    out, k = [], 0
    for i in range(int(sec * FPS)):
        t = i / FPS
        k = 0 if t < start else int((min(t, end) - start) / every) + 1
        out.append(pan(texture(10 + k), 5 * np.sin(i / 30)))
    return out


def shaking(sec=6, start=2.0, end=4.0):
    a, out = texture(3, scale=14), []
    for i in range(int(sec * FPS)):
        t = i / FPS
        if start <= t < end:
            out.append(pan(a, 18 * np.sin(t * 2 * np.pi * 5), 14 * np.cos(t * 2 * np.pi * 4)))
        else:
            out.append(pan(a, 4 * np.sin(i / 40)))
    return out


def zooming(sec=6, start=2.0, end=4.0):
    a, out = texture(4, scale=14), []
    for i in range(int(sec * FPS)):
        t = i / FPS
        z = 1.0 if t < start else 1.0 + 0.5 * abs(((t - start) % 1.0) * 2 - 1) if t < end else 1.0
        out.append(pan(a, 0, 0, z))
    return out


def split_screen(sec=6):
    """Top: slow talking-head-like movement. Bottom: constantly scrolling 'gameplay'."""
    top = texture(5, W, H // 2, tint=(200, 150, 120))
    game = texture(6, W, H * 3, scale=16, tint=(30, 90, 220))
    out = []
    for i in range(int(sec * FPS)):
        a = pan(top, 9 * np.sin(i / 9), 5 * np.sin(i / 7))
        y = int(i * 7) % (H * 3 - H // 2)
        out.append(np.vstack([a, game[y:y + H // 2]]))
    return out


def caption_bar(sec=6):
    """A still white caption bar over one video: must not count as split screen."""
    out = calm(sec)
    for i, f in enumerate(out):
        f[:] = pan(f, 12 * np.sin(i / 12))
        f[:220] = 245
    return out


# ---- audio
def _t(sec):
    return np.arange(int(sec * SR)) / SR


def speech_like(sec, level=0.12, seed=0):
    """Pulsed harmonics with syllables, pauses and soft 's' sounds."""
    t, r = _t(sec), np.random.default_rng(seed)
    f0 = 130 + 20 * np.sin(2 * np.pi * 0.7 * t)
    ph = 2 * np.pi * np.cumsum(f0) / SR
    x = sum(np.sin(k * ph) / k ** 1.3 for k in range(1, 25))
    x *= np.clip(np.sin(2 * np.pi * 2.2 * t) + 0.45, 0.02, 1) * level
    for s in np.arange(0.4, sec - 0.2, 0.9):
        i = int(s * SR)
        n = np.diff(r.normal(size=int(0.09 * SR) + 1)) * np.hanning(int(0.09 * SR))
        x[i:i + len(n)] += n * level * 0.35
    return x


def with_loud(sec, at=3.0, dur=0.5):
    x = speech_like(sec, 0.04)
    i, n = int(at * SR), int(dur * SR)
    x[i:i + n] += 0.7 * np.random.default_rng(1).normal(size=n).cumsum() / 60
    x[i:i + n] += 0.5 * np.sin(2 * np.pi * 220 * np.arange(n) / SR)
    return x


def with_tone(sec, at=2.0, dur=1.0, hz=7000):
    x = speech_like(sec, 0.06)
    i, n = int(at * SR), int(dur * SR)
    x[i:i + n] += 0.12 * np.sin(2 * np.pi * hz * np.arange(n) / SR)
    return x


def with_screech(sec, at=3.0, dur=0.8):
    """Rough scream: 2.5-5 kHz harmonics amplitude-modulated at 70 Hz."""
    x = speech_like(sec, 0.05)
    i, n = int(at * SR), int(dur * SR)
    t = np.arange(n) / SR
    s = sum(np.sin(2 * np.pi * f * t + 3 * np.sin(2 * np.pi * 9 * t)) for f in (2600, 3300, 4100, 5200))
    x[i:i + n] += 0.12 * s * (0.5 + 0.5 * np.sin(2 * np.pi * 70 * t))
    return x


def with_clicks(sec, times=(2.0, 2.6, 3.1, 3.5), level=0.3):
    """Mouse-like clicks: 3 ms noise bursts that die away quickly."""
    x, r = speech_like(sec, 0.05), np.random.default_rng(5)
    for t in times:
        i = int(t * SR)
        x[i:i + 400] += level * r.normal(size=400) * np.exp(-np.arange(400) / 70)
    return x


# ---- muxing: separate fragmented tracks, as DASH delivers them
def _open(buf, frag):
    opts = {"movflags": "frag_keyframe+empty_moov+default_base_moof"} if frag else {}
    return av.open(buf, "w", format="mp4", options=opts)


def _video_stream(c, frames):
    s = c.add_stream("libx264", rate=FPS, options={"preset": "veryfast", "crf": "20"})
    k = s.codec_context
    k.width, k.height, k.pix_fmt, k.gop_size = frames[0].shape[1], frames[0].shape[0], "yuv420p", FPS
    return s


def _add_video(c, s, frames):
    for f in frames:
        c.mux(s.encode(av.VideoFrame.from_ndarray(f, format="rgb24")))
    c.mux(s.encode())


def _audio_stream(c):
    return c.add_stream("aac", rate=SR, layout="stereo")


def _add_audio(c, s, x):
    x = np.clip(x, -1, 1).astype(np.float32)
    f = av.AudioFrame.from_ndarray(np.stack([x, x]), format="fltp", layout="stereo")
    f.sample_rate, f.pts, f.time_base = SR, 0, Fraction(1, SR)
    c.mux(s.encode(f))
    c.mux(s.encode())


def video_mp4(frames):
    b = io.BytesIO()
    with _open(b, True) as c:
        _add_video(c, _video_stream(c, frames), frames)
    return b.getvalue()


def audio_mp4(x):
    b = io.BytesIO()
    c = av.open(b, "w", format="mp4", options={
        "movflags": "empty_moov+default_base_moof", "frag_duration": "1000000"})
    with c:
        _add_audio(c, _audio_stream(c), x)
    return b.getvalue()


def plain_mp4(frames, x):
    b = io.BytesIO()
    with _open(b, False) as c:
        v, a = _video_stream(c, frames), _audio_stream(c)
        _add_video(c, v, frames)
        _add_audio(c, a, x)
    return b.getvalue()
