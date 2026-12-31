import json
import struct

import numpy as np
import pytest

import clips
from reeldetox import config
from reeldetox.fmp4 import BoxSplitter, NotMp4
from reeldetox.pipeline import Session, find_overload

CFG = config.load()
VM, AM = 'video/mp4; codecs="avc1.64001f"', 'audio/mp4; codecs="mp4a.40.2"'


def run(frames=None, audio=None, level="medium", size=50_000, classifier=None):
    s = Session(CFG, level, classifier)
    for name, mime, data in (("v", VM, frames and clips.video_mp4(frames)),
                             ("a", AM, None if audio is None else clips.audio_mp4(audio))):
        for i in range(0, len(data or b""), size):
            s.feed(name, mime, data[i:i + size])
    s.finish()
    snap = s.snapshot()
    assert snap["stats"]["error"] is None
    return snap


def of(snap, kind):
    return [e for e in snap["events"] if e["type"] == kind]


def kinds(snap):
    return {e["type"] for e in snap["events"]}


def covers(events, a, b, slack=0.4):
    assert events, "nothing detected"
    assert events[0]["start"] <= a + 0.05, events
    assert events[0]["start"] >= a - slack - 0.2, events
    assert max(e["end"] for e in events) >= b - 0.1, events


# ---- must stay silent
@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_calm_reel_triggers_nothing(level):
    assert run(clips.calm(), clips.speech_like(6), level)["events"] == []


def test_caption_bar_is_not_split_screen():
    assert "split" not in kinds(run(clips.caption_bar()))


def test_flash_is_not_counted_as_cuts():
    s = run(clips.flashing())
    assert "cuts" not in kinds(s) and s["cutsPerMinute"] == 0


@pytest.mark.parametrize("clip", [clips.shaking, clips.zooming])
def test_camera_movement_is_not_flashing(clip):
    assert kinds(run(clip())) == {"motion"}


# ---- must be found, at the right time
def test_full_frame_flash():
    covers(of(run(clips.flashing()), "flash"), 3.0, 4.5)


def test_small_flash_with_constant_average_brightness():
    f = clips.small_flash()
    means = [x.mean() for x in f]
    assert max(means) - min(means) < 8            # average brightness would miss it
    covers(of(run(f), "flash"), 2.0, 4.0)


def test_slow_blink_is_allowed_at_low():
    s = run(clips.flashing(hz=2, start=1, end=5), level="low")
    assert "flash" not in kinds(s)


def test_rapid_cuts():
    s = run(clips.cuts())
    e = of(s, "cuts")
    covers(e, 2.0, 5.6)
    want = np.arange(2.0, 5.7, 0.6) + 2 / 30    # B-frame offset, which Chrome also shows
    got = np.array(e[0]["times"])
    assert len(got) == len(want) and np.abs(got - want).max() < 0.05


def test_shake():
    covers(of(run(clips.shaking()), "motion"), 2.0, 4.0, 0.6)


def test_zoom():
    covers(of(run(clips.zooming()), "motion"), 2.0, 4.0, 0.6)


def test_split_screen_picks_the_busy_half():
    e = of(run(clips.split_screen()), "split")
    assert len(e) == 1 and e[0]["axis"] == "y"
    assert e[0]["region"][1] == 1.0 and abs(e[0]["region"][0] - 0.5) < 0.03
    assert e[0]["end"] - e[0]["start"] > 5


def test_model_can_overrule_split_screen():
    e = of(run(clips.split_screen(), classifier=lambda h: [0.9, 0.1]), "split")
    assert e[0]["region"][0] == 0.0 and e[0]["chosen_by"] == "model"
    assert not of(run(clips.split_screen(), classifier=lambda h: [0.1, 0.1]), "split")


def test_sudden_loudness():
    s = run(audio=clips.with_loud(6))
    covers(of(s, "loudness"), 3.0, 3.5)
    long = of(run(audio=clips.with_loud(6, 2.0, 1.2)), "loudness")
    covers(long, 2.0, 3.2)


def test_high_tone():
    s = run(audio=clips.with_tone(6))
    covers(of(s, "pitch"), 2.0, 3.0)


def test_screech():
    s = run(audio=clips.with_screech(6))
    covers(of(s, "screech"), 3.0, 3.8)


def test_clicks():
    e = of(run(audio=clips.with_clicks(6)), "click")
    got = [t for x in e for t in x["times"]]
    assert len(got) == 4 and np.abs(np.array(got) - [2.0, 2.6, 3.1, 3.5]).max() < 0.03


def test_low_ignores_a_few_stray_clicks():
    assert not of(run(audio=clips.with_clicks(6, (3.0,)), level="low"), "click")


def test_talking_after_a_pause_is_not_sudden():
    x = np.concatenate([clips.speech_like(3, 0.12), np.zeros(3 * clips.SR), clips.speech_like(3, 0.12)])
    assert "loudness" not in kinds(run(audio=x))


# ---- plumbing
def test_odd_chunk_sizes_give_identical_results():
    f, a = clips.flashing(), clips.with_loud(6)
    assert run(f, a, size=777)["events"] == run(f, a, size=10 ** 9)["events"]


def test_quality_switch_does_not_duplicate():
    s = Session(CFG)
    data = clips.video_mp4(clips.flashing())
    s.feed("v", VM, data)
    n = s.frames
    s.feed("v", VM, data)
    s.finish()
    assert s.frames <= n + 4


def test_pause_in_download_changes_nothing():
    v, a = clips.video_mp4(clips.flashing()), clips.audio_mp4(clips.with_loud(6))
    s = Session(CFG)
    for name, mime, d in (("v", VM, v), ("a", AM, a)):
        s.feed(name, mime, d[:len(d) // 3])
    assert s.drain() and not s.drain()
    for name, mime, d in (("v", VM, v), ("a", AM, a)):
        s.feed(name, mime, d[len(d) // 3:])
    s.finish()
    want = run(clips.flashing(), clips.with_loud(6))["events"]
    got = s.snapshot()["events"]
    assert [e["type"] for e in got] == [e["type"] for e in want]
    assert all(abs(x["start"] - y["start"]) < 0.1 for x, y in zip(got, want))


def test_gpu_failure_returns_its_slot():
    from reeldetox import decoder
    for _ in range(6):
        decoder._gpu_state.update(ok=None)
        t = decoder.VideoTrack()
        list(t.decode(whole=clips.plain_mp4(clips.calm(0.5), clips.speech_like(2)[:24000])))
        t.release()
    assert decoder._gpu_slots._value == 4


def test_plain_file():
    s = Session(CFG)
    s.feed_file(clips.plain_mp4(clips.flashing(), clips.with_loud(6)))
    assert {"flash", "loudness"} <= kinds(s.snapshot())


def test_look_ahead_is_reported_before_the_end():
    s = Session(CFG)
    data = clips.video_mp4(clips.flashing())
    s.feed("v", VM, data[:len(data) * 9 // 10])
    assert 3 < s.snapshot()["analysedUntil"] < 6


def test_overload_needs_three_effects():
    ev = lambda k, a, b: {"type": k, "start": a, "end": b}
    assert find_overload([ev("flash", 0, 1), ev("cuts", 2, 3)]) is None
    assert find_overload([ev("flash", 0, 1), ev("cuts", 2, 3), ev("pitch", 9, 10)])["at"] == 0
    assert find_overload([ev("flash", 0, 1), ev("cuts", 2, 3), ev("pitch", 19, 20)]) is None


def test_non_mp4_is_rejected():
    with pytest.raises(NotMp4):
        BoxSplitter().feed(b"\x1a\x45\xdf\xa3" + b"\0" * 20)


def test_server_refuses_websites_and_serves_extensions():
    import asyncio
    from websockets.asyncio.client import connect
    from websockets.exceptions import InvalidStatus
    from reeldetox.server import Engine
    cfg = {**CFG, "server": {**CFG["server"], "port": 8799}}

    async def go():
        async with Engine(cfg, load_model=False).serve():
            url = "ws://127.0.0.1:8799"
            for bad in ("https://evil.example", "https://www.instagram.com", None):
                with pytest.raises(InvalidStatus):
                    async with connect(url, origin=bad):
                        pass
            async with connect(url, origin="chrome-extension://" + "a" * 32) as ws:
                assert json.loads(await ws.recv())["op"] == "hello"
                h = json.dumps({"op": "chunk", "stream": "s1", "track": "v", "mime": VM}).encode()
                await ws.send(struct.pack(">I", len(h)) + h + clips.video_mp4(clips.flashing()))
                while True:
                    m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                    if m["analysedUntil"] > 5:
                        break
                assert any(e["type"] == "flash" for e in m["events"])
    asyncio.run(go())
