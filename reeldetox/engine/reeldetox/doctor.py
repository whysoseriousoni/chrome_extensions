"""Checks this PC step by step: python -m reeldetox.doctor"""
import io
import logging
import shutil
import socket
import subprocess
import sys


def line(ok, text, fix=""):
    print(f"  [{'OK' if ok else '!!'}] {text}" + (f"\n       -> {fix}" if fix and not ok else ""))
    return ok


def _clip():
    """3 s test reel that flashes 6 times a second from 1.0 s to 2.5 s."""
    import av
    import numpy as np
    b = io.BytesIO()
    base = np.random.default_rng(0).integers(60, 160, (40, 23, 3), np.uint8).repeat(32, 0).repeat(32, 1)[:1280, :720]
    with av.open(b, "w", format="mp4", options={"movflags": "frag_keyframe+empty_moov+default_base_moof"}) as c:
        s = c.add_stream("libx264", rate=30, options={"preset": "veryfast"})
        k = s.codec_context
        k.width, k.height, k.pix_fmt, k.gop_size = 720, 1280, "yuv420p", 30
        for i in range(90):
            on = 30 <= i < 75 and int((i - 30) / 2.5) % 2 == 0
            f = np.full_like(base, 250) if on else base
            c.mux(s.encode(av.VideoFrame.from_ndarray(f, format="rgb24")))
        c.mux(s.encode())
    return b.getvalue()


def main():
    logging.basicConfig(level=logging.ERROR)
    print("\nReelDetox check\n")
    good = line(sys.version_info >= (3, 11), f"Python {sys.version.split()[0]}", "Install Python 3.12")
    try:
        import av
        import cv2
        import numpy
        import websockets
        line(True, f"Libraries: av {av.__version__}, opencv {cv2.__version__}, numpy {numpy.__version__}, "
                   f"websockets {websockets.__version__}")
    except ImportError as e:
        line(False, f"Libraries: {e}", "Run setup.bat again")
        return 1

    smi = shutil.which("nvidia-smi")
    name = ""
    if smi:
        r = subprocess.run([smi, "--query-gpu=name,driver_version", "--format=csv,noheader"],
                           capture_output=True, text=True)
        name = r.stdout.strip()
    line(bool(name), f"Nvidia driver: {name or 'not found'}", "Install the driver from nvidia.com/drivers, then restart")

    from . import config, decoder
    from .pipeline import Session
    cfg = config.load()
    s = Session(cfg)
    s.feed("v", 'video/mp4; codecs="avc1.64001f"', _clip())
    s.finish()
    snap = s.snapshot()
    g = decoder.gpu_status()
    line(bool(g["ok"]), f"GPU video decoding: {'working' if g['ok'] else g['reason']}",
         "ReelDetox still works on the CPU. Update the Nvidia driver to use the GPU.")
    flashes = [e for e in snap["events"] if e["type"] == "flash"]
    good &= line(bool(flashes) and abs(flashes[0]["start"] - 0.9) < 0.2,
                 f"Test reel: flashing found at {flashes[0]['start']:.2f} s" if flashes else "Test reel: flashing NOT found",
                 "Copy this window's text and send it for a fix")
    line(True, f"Speed: 3 s of video checked in {snap['stats']['busySeconds']:.2f} s")

    try:
        import torch
        cuda = torch.cuda.is_available()
        line(cuda, f"Gameplay model (optional): torch {torch.__version__}, GPU {'ready' if cuda else 'not available'}",
             "Run setup-gpu-model.bat again")
    except ImportError:
        print("  [--] Gameplay model (optional): not installed")

    with socket.socket() as k:
        busy = k.connect_ex((cfg["server"]["host"], cfg["server"]["port"])) == 0
    print(f"  [--] Engine: {'already running' if busy else 'not running yet. Open start.bat'}")
    print("\nReady.\n" if good else "\nFix the lines marked !! first.\n")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
