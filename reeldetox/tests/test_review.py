import asyncio
import json
import struct

import numpy as np
import pytest

import clips
from reeldetox import config
from reeldetox.pipeline import Session
from reeldetox.review import Review
from reeldetox.tuning import Tuning

CFG = config.load()


def session(frames=None, audio=None):
    s = Session(CFG)
    if frames:
        s.feed("v", 'video/mp4; codecs="avc1.64001f"', clips.video_mp4(frames))
    if audio is not None:
        s.feed("a", 'audio/mp4; codecs="mp4a.40.2"', clips.audio_mp4(audio))
    s.finish()
    return s


@pytest.fixture
def review(tmp_path):
    return Review(CFG, Tuning(tmp_path), tmp_path)


def mark(verdict, effect, start, end, **k):
    return {"verdict": verdict, "effect": effect, "start": start, "end": end, "level": "medium", **k}


FEW_CUTS = clips.cuts(8, every=1.1, start=2.0, end=5.4)         # 4 cuts: just under the limit


def test_missed_moment_gets_the_smallest_tested_change(review):
    m = review.add(mark("missed", "cuts", 2.2, 5.0), session(FEW_CUTS))
    s = m["suggestion"]
    assert m["status"] == "suggested" and s["kind"] == "threshold"
    assert s["changes"] == [{"key": "count", "label": "Cuts needed", "unit": "cuts", "from": 5, "to": 4}]
    assert s["measured"][0]["seen"] == 4
    assert review.tuning.over == {}                              # nothing changes before approval
    review.accept(m["id"])
    assert review.tuning.apply(CFG)["medium"]["cuts"]["count"] == 4
    assert all(ok for *_, ok in review.check_all())


def test_undo_restores_numbers_and_mark(review):
    m = review.add(mark("missed", "cuts", 2.2, 5.0), session(FEW_CUTS))
    review.accept(m["id"])
    assert review.undo()["mark"] == m["id"]
    assert review.tuning.apply(CFG) == CFG and review.marks[m["id"]]["status"] == "suggested"
    assert review.undo() is None


def test_wrong_filter_gets_a_less_sensitive_setting(review):
    f = clips.cuts(8, every=0.8, start=2.0, end=6.0)
    s = review.add(mark("wrong", "cuts", 2.0, 5.5), session(f))["suggestion"]
    assert s["kind"] == "threshold"
    assert all((c["to"] > c["from"]) == (c["key"] == "count") for c in s["changes"])


def test_conflict_with_an_earlier_mark_is_reported_and_blocks_auto(review):
    review.tuning.set_policy({"mode": "auto"})
    keep = review.add(mark("wrong", "cuts", 2.2, 5.0), session(FEW_CUTS))
    assert keep["suggestion"]["kind"] == "none"                  # already fine
    m = review.add(mark("missed", "cuts", 2.2, 5.0), session(FEW_CUTS))
    assert m["suggestion"]["broken"] == [keep["id"]]
    assert m["status"] == "suggested" and review.tuning.over == {}


def test_auto_applies_when_nothing_breaks(review):
    review.tuning.set_policy({"mode": "auto"})
    m = review.add(mark("missed", "cuts", 2.2, 5.0), session(FEW_CUTS))
    assert m["status"] == "applied" and review.tuning.history[-1]["by"] == "automatic"


def test_locked_effect_is_left_alone(review):
    review.tuning.set_policy({"mode": "auto", "locked": ["cuts"]})
    m = review.add(mark("missed", "cuts", 2.2, 5.0), session(FEW_CUTS))
    assert m["suggestion"]["kind"] == "none" and "locked" in m["suggestion"]["reason"]


def test_step_limit_is_respected(review):
    two = clips.cuts(8, every=1.5, start=2.0, end=4.9)           # only 2 cuts
    review.tuning.set_policy({"maxStep": "small"})
    m = review.add(mark("missed", "cuts", 2.0, 3.6), session(two))
    assert m["suggestion"]["kind"] == "code" and m["suggestion"]["beyond"]["count"] == 2
    review.tuning.set_policy({"maxStep": "large"})
    assert review.refresh(m["id"])["suggestion"]["kind"] == "threshold"


def test_impossible_request_becomes_a_brief(review):
    m = review.add(mark("missed", "flash", 2, 4, note="This annoys me"), session(clips.calm()))
    assert m["status"] == "needs code"
    b = review.brief(m["id"])
    for part in ("Flashing lights", "This annoys me", "detectors/flash.py", "2.00 s to 4.00 s", m["reel"]):
        assert part in b
    assert (review.root / "briefs" / f"{m['id']}.md").exists()


def test_good_example_protects_a_reel(review):
    ok = review.add(mark("good", None, 0, 8), session(FEW_CUTS))
    m = review.add(mark("missed", "cuts", 2.2, 5.0), session(FEW_CUTS))
    assert ok["id"] in m["suggestion"]["broken"]


def test_quiet_click_is_learned(review):
    x = clips.speech_like(6, 0.1)
    i = int(2.62 * clips.SR)
    x[i:i + 300] += 0.015 * np.random.default_rng(3).normal(size=300) * np.exp(-np.arange(300) / 60)
    m = review.add(mark("missed", "click", 2.5, 2.7), session(audio=x))
    assert [(c["key"], c["from"]) for c in m["suggestion"]["changes"]] == [("stand_out_db", 10)]
    review.accept(m["id"])
    assert all(ok for *_, ok in review.check_all())


def test_strength_change_is_logged_and_undone(review):
    look = {"kind": "look", "effect": "pitch", "key": "pitchDb", "label": "Turn down by", "unit": "dB", "from": 22, "to": 30}
    m = review.add(mark("weak", "pitch", 1, 2, look=look), session(audio=clips.with_tone(6)))
    assert m["suggestion"] == look
    review.accept(m["id"])
    assert review.undo()["changes"][0]["from"] == 22


def test_marks_and_numbers_survive_a_restart(review, tmp_path):
    m = review.add(mark("missed", "cuts", 2.2, 5.0), session(FEW_CUTS))
    review.accept(m["id"])
    again = Review(CFG, Tuning(tmp_path), tmp_path)
    assert again.marks[m["id"]]["status"] == "applied"
    assert again.tuning.apply(CFG)["medium"]["cuts"]["count"] == 4
    again.delete(m["id"])
    assert not list((tmp_path / "reels").iterdir()) and not list((tmp_path / "marks").iterdir())


def test_hand_edits_are_clamped(review):
    review.tuning.change(CFG, "high", "click", {"rise_db": 999}, "x", "you")
    assert review.tuning.apply(CFG)["high"]["click"]["rise_db"] == 32
    review.tuning.reset()
    assert review.tuning.apply(CFG) == CFG


def test_accepting_rechecks_the_open_reel(tmp_path):
    from websockets.asyncio.client import connect
    from reeldetox.server import Engine
    cfg = {**CFG, "server": {**CFG["server"], "port": 8798}}

    async def go():
        async with Engine(cfg, load_model=False, data=tmp_path).serve(), \
                connect("ws://127.0.0.1:8798", origin="chrome-extension://" + "b" * 32) as ws:
            async def until(test):
                while True:
                    m = json.loads(await asyncio.wait_for(ws.recv(), 30))
                    if test(m):
                        return m
            for op, data in (("chunk", clips.video_mp4(FEW_CUTS)), ("end", b"")):
                h = json.dumps({"op": op, "stream": "1|x", "track": "v", "mime": 'video/mp4; codecs="avc1"'}).encode()
                await ws.send(struct.pack(">I", len(h)) + h + data)
            m = await until(lambda m: m["op"] == "analysis" and m["ended"])
            assert not m["events"]
            ask = lambda **k: ws.send(json.dumps({"op": "studio", **k}))
            await ask(req=1, do="mark", stream="1|x", mark={"verdict": "missed", "effect": "cuts", "start": 2.2, "end": 5})
            r = await until(lambda m: m.get("req") == 1)
            await ask(req=2, do="accept", id=r["data"]["id"])
            await until(lambda m: m.get("req") == 2 and "error" not in m)
            m = await until(lambda m: m["op"] == "analysis")
            assert [e["type"] for e in m["events"]] == ["cuts"]
            await ask(req=3, do="policy", policy={"mode": "manual"})
            await ask(req=4, do="accept", id=r["data"]["id"])
            assert "never applied" in (await until(lambda m: m.get("req") == 4))["error"]
            await ask(req=5, do="state")
            assert (await until(lambda m: m.get("req") == 5))["data"]["policy"]["mode"] == "manual"
    asyncio.run(go())
