"""Local WebSocket server. Accepts connections from Chrome extensions only.

Binary message: 4-byte big-endian header length, JSON header, payload bytes.
Headers: {op: "chunk"|"file"|"end"|"drop", stream, track, mime, offset, abort}
Text messages: {op: "settings", sensitivity}, {op: "ping"},
{op: "studio", req, do: "state"|"mark"|"accept"|..., ...} answered by {op: "reply", req, ...}
"""
import argparse
import asyncio
import json
import logging
import re
import struct
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from . import __version__, config, gameplay_model
from .decoder import gpu_status
from .pipeline import Session
from .review import Review
from .tuning import Tuning

log = logging.getLogger("reeldetox")
MAX_SESSIONS = 40
REDO = 5           # most recent reels re-checked when settings change


class Client:
    def __init__(self, engine, ws):
        self.engine, self.ws = engine, ws
        self.level = "medium"
        self.sessions = OrderedDict()
        self.queues = {}

    async def send(self, msg):
        try:
            await self.ws.send(json.dumps(msg))
        except ConnectionClosed:
            pass

    def session(self, key):
        s = self.sessions.get(key)
        if s is None:
            s = self.sessions[key] = Session(self.engine.cfg, self.level, self.engine.classifier)
            while len(self.sessions) > MAX_SESSIONS:
                old, _ = self.sessions.popitem(last=False)
                self._stop(old)
        self.sessions.move_to_end(key)
        return s

    def _stop(self, key):
        q = self.queues.pop(key, None)
        if q:
            q[0].put_nowait(None)

    def enqueue(self, head, payload):
        key = head["stream"]
        if head["op"] == "drop":
            self.sessions.pop(key, None)
            self._stop(key)
            return
        self.session(key)
        if key not in self.queues:
            q = asyncio.Queue()
            self.queues[key] = (q, asyncio.create_task(self._worker(key, q)))
        self.queues[key][0].put_nowait((head, payload))

    async def sweep(self):
        while True:
            await asyncio.sleep(3)
            for key, s in list(self.sessions.items()):
                if not s.drained and not s.ended and time.monotonic() - s.fed_at > 6:
                    self.enqueue({"op": "drain", "stream": key}, b"")

    async def _worker(self, key, q):
        """Chunks of one reel stay in order; different reels run in parallel."""
        loop = asyncio.get_running_loop()
        while (item := await q.get()) is not None:
            head, payload = item
            s = self.sessions.get(key)
            if s is None:
                return

            def progress():
                snap = s.snapshot()
                asyncio.run_coroutine_threadsafe(
                    self.send({"op": "analysis", "stream": key, **snap}), loop)

            def work():
                if head["op"] == "chunk":
                    s.feed(head["track"], head["mime"], payload, head.get("offset", 0.0),
                           head.get("abort", False), progress)
                elif head["op"] == "file":
                    s.feed_file(payload, progress)
                elif head["op"] == "drain":
                    s.drain()
                elif head["op"] == "end":
                    s.finish()
                elif head["op"] == "redo" and s.complete_copy:
                    new = Session(self.engine.cfg, self.level, self.engine.classifier)
                    new.replay(list(s.blobs), s.ended)
                    s.video.release()
                    self.sessions[key] = new
                    return new.snapshot()
                return s.snapshot()
            try:
                snap = await loop.run_in_executor(self.engine.pool, work)
            except Exception as e:
                log.exception("Reel %s failed", key)
                s.error = f"{type(e).__name__}: {e}"
                snap = s.snapshot()
            await self.send({"op": "analysis", "stream": key, **snap})


    def redo(self):
        for key in list(self.sessions)[-REDO:]:
            self.enqueue({"op": "redo", "stream": key}, b"")

    async def studio(self, m):
        e, loop = self.engine, asyncio.get_running_loop()

        def work():
            r, do, look = e.review, m["do"], None
            before = e.cfg
            if do == "mark":
                s = self.sessions.get(m.get("stream"))
                r.add({**m["mark"], "level": self.level}, s)
                mark = next(reversed(r.marks.values()))
                data = mark
                if mark["status"] == "applied" and mark["suggestion"]["kind"] in ("look", "mode"):
                    look = mark["suggestion"]
            elif do == "accept":
                if r.tuning.policy["mode"] == "manual":
                    raise ValueError("Your change rules say suggestions are never applied.")
                data = r.accept(m["id"])
                if data["suggestion"]["kind"] in ("look", "mode"):
                    look = data["suggestion"]
            elif do == "undo":
                data = r.undo()
                if data and data["kind"] in ("look", "mode"):
                    c = data["changes"][0]
                    look = {"kind": data["kind"], "effect": data["effect"], "key": c["key"], "to": c["from"]}
            elif do == "refresh":
                data = r.refresh(m["id"])
            elif do == "dismiss":
                data = r.dismiss(m["id"])
            elif do == "delete":
                data = r.delete(m["id"])
            elif do == "brief":
                data = r.brief(m["id"])
            elif do == "policy":
                data = r.tuning.set_policy(m["policy"])
            elif do == "number":
                data = r.tuning.change(e.base, m["level"], m["effect"], {m["key"]: m["value"]}, "Changed by hand", "you")
            elif do == "reset":
                data = r.tuning.reset()
            elif do == "state":
                data = r.state()
            else:
                raise ValueError(f"unknown request {do!r}")
            e.cfg = r.tuning.apply(e.base)
            return data, look, e.cfg != before

        try:
            data, look, changed = await loop.run_in_executor(e.review_pool, work)
        except Exception as err:
            if not isinstance(err, ValueError):
                log.exception("Review request failed")
            await self.send({"op": "reply", "req": m["req"], "error": str(err) or type(err).__name__})
            return
        await self.send({"op": "reply", "req": m["req"], "data": data, "look": look})
        if changed:
            self.redo()


class Engine:
    def __init__(self, cfg, load_model=True, data=None):
        self.base = cfg
        tuning = Tuning(data)
        self.cfg = tuning.apply(cfg)
        self.review_pool = ThreadPoolExecutor(1)      # one at a time, never blocks playback
        self.pool = ThreadPoolExecutor(cfg["server"]["workers"])
        self.classifier, self.model_status = (
            gameplay_model.load(cfg["gameplay_model"]["enabled"]) if load_model else (None, "off"))
        self.review = Review(cfg, tuning, data, self.classifier)

    def hello(self):
        return {"op": "hello", "version": __version__, "gpu": gpu_status(),
                "gameplayModel": self.model_status}

    async def handle(self, ws):
        c = Client(self, ws)
        log.info("Extension connected")
        await c.send(self.hello())
        sweeper = asyncio.create_task(c.sweep())
        jobs = set()
        try:
            async for msg in ws:
                if isinstance(msg, str):
                    m = json.loads(msg)
                    if m.get("op") == "settings" and m.get("sensitivity") in config.LEVELS:
                        if m["sensitivity"] != c.level:
                            c.level = m["sensitivity"]
                            c.redo()
                    elif m.get("op") == "studio":
                        jobs.add(j := asyncio.create_task(c.studio(m)))
                        j.add_done_callback(jobs.discard)
                    elif m.get("op") == "ping":
                        await c.send({**self.hello(), "op": "pong"})
                    continue
                n = struct.unpack_from(">I", msg)[0]
                c.enqueue(json.loads(msg[4:4 + n]), msg[4 + n:])
        except ConnectionClosed:
            pass
        finally:
            sweeper.cancel()
            for k in list(c.queues):
                c._stop(k)
            log.info("Extension disconnected")

    def serve(self):
        s = self.cfg["server"]
        # Websites also can reach 127.0.0.1, so anything but an extension is refused.
        return serve(self.handle, s["host"], s["port"], max_size=128 * 2 ** 20,
                     origins=[re.compile(r"chrome-extension://[a-p]{32}")], compression=None)


async def run(engine):
    async with engine.serve() as srv:
        s = engine.cfg["server"]
        log.info("ReelDetox engine %s on %s:%s", __version__, s["host"], s["port"])
        log.info("Gameplay model: %s", engine.model_status)
        log.info("Leave this window open while you use Instagram. Ctrl+C stops it.")
        await srv.serve_forever()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--no-model", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("websockets").setLevel(logging.ERROR)
    logging.getLogger("libav").setLevel(logging.ERROR)
    try:
        asyncio.run(run(Engine(config.load(a.config), not a.no_model)))
    except KeyboardInterrupt:
        pass
    except OSError as e:
        raise SystemExit(f"Could not start: {e}\nIs another ReelDetox window already open?")


if __name__ == "__main__":
    main()
