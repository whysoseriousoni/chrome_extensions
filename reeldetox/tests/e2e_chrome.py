"""Full run in real Chrome: extension + engine + a stand-in reel page.

The page is served at instagram.com by the test browser only (nothing leaves
this PC) and feeds a synthetic reel to the player in chunks, as streaming does.
Needs: pip install playwright && playwright install chromium
"""
import asyncio
import base64
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "tests")]
import cv2                                              # noqa: E402
import numpy as np                                      # noqa: E402
from playwright.async_api import async_playwright       # noqa: E402

import clips                                            # noqa: E402
from reeldetox import config                            # noqa: E402
from reeldetox.detectors.flash import FlashDetector     # noqa: E402
from reeldetox.server import Engine                     # noqa: E402

PAGE = """<!doctype html><title>reel</title><style>body{margin:0;background:#fff}
#w{position:relative;width:270px;height:480px}video{width:270px;height:480px;object-fit:cover}
#ui{position:absolute;right:6px;bottom:6px;width:20px;height:20px;background:#0f0}</style>
<div id=w><video muted playsinline></video><div id=ui></div></div><script>
const q=new URLSearchParams(location.search),v=document.querySelector('video');
window.log=[];
async function mse(){const ms=new MediaSource();v.src=URL.createObjectURL(ms);
 await new Promise(r=>ms.onsourceopen=r);
 const sb=[['video/mp4; codecs="avc1.64001e"','/v.mp4'],['audio/mp4; codecs="mp4a.40.2"','/a.mp4']]
  .map(([m,u])=>[ms.addSourceBuffer(m),u]);
 await Promise.all(sb.map(async([b,u])=>{const d=new Uint8Array(await(await fetch(u)).arrayBuffer());
  for(let i=0;i<d.length;i+=40000){b.appendBuffer(d.subarray(i,i+40000));await new Promise(r=>b.onupdateend=r);
   await new Promise(r=>setTimeout(r,+q.get('gap')||5));}}));ms.endOfStream();}
v.onpause=()=>log.push(['pause',v.currentTime]);v.onplaying=()=>log.push(['playing',v.currentTime,performance.now()]);
if(q.get('plain'))v.src='https://scontent.cdninstagram.com/r.mp4?sig=1';else mse();
if(q.get('loop'))v.loop=true;if(q.get('sound'))v.muted=false;v.play();</script>"""


async def play(ctx, name, frames, audio, settings=None, query="", seconds=None, during=None):
    sw = ctx.service_workers[0] if ctx.service_workers else await ctx.wait_for_event("serviceworker")
    await sw.evaluate("s => chrome.storage.local.set({settings: s})", settings or {})
    files = {"/v.mp4": clips.video_mp4(frames), "/a.mp4": clips.audio_mp4(audio)}
    plain = clips.plain_mp4(frames, audio) if "plain" in query else b""

    async def route(r):
        u = r.request.url
        path = "/" + u.split("/", 3)[3].split("?")[0]
        if path in files:
            await r.fulfill(body=files[path], content_type="video/mp4")
        elif path == "/r.mp4":
            await r.fulfill(body=plain, content_type="video/mp4")
        else:
            # A strict policy like a large site's: nothing but the page's own files may run.
            await r.fulfill(body=PAGE, content_type="text/html", headers={"content-security-policy":
                            "default-src 'self'; script-src 'self' 'unsafe-inline'; worker-src 'self'; "
                            "media-src 'self' blob: https://scontent.cdninstagram.com; style-src 'self' 'unsafe-inline'"})
    await ctx.unroute_all()
    await ctx.route("**/*.instagram.com/**", route)
    await ctx.route("**/*.cdninstagram.com/**", route)
    page = await ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    await page.set_viewport_size({"width": 270, "height": 480})
    cdp = await ctx.new_cdp_session(page)
    shots = []

    async def shot(e):
        shots.append((e["metadata"]["timestamp"], e["data"]))
        await cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
    cdp.on("Page.screencastFrame", lambda e: asyncio.ensure_future(shot(e)))
    await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 80, "maxWidth": 270, "maxHeight": 480})
    await page.goto(f"https://www.instagram.com/reel/{name}/?{query}")
    clock = []
    end = time.time() + (seconds or len(frames) / clips.FPS + 2.5)
    while time.time() < end:
        clock.append((time.time(), await page.evaluate("document.querySelector('video').currentTime")))
        if during:
            await during(page, clock[-1][1])
        await asyncio.sleep(0.05)
    await cdp.send("Page.stopScreencast")
    report = await sw.evaluate("""async () => { const t = await chrome.tabs.query({});
        for (const x of t.reverse()) { try { return await chrome.tabs.sendMessage(x.id, {t:'report'}, {frameId:0}); } catch {} } }""")
    log = await page.evaluate("log")
    await page.close()
    ct, cv = zip(*clock)
    pics = [(float(np.interp(ts, ct, cv)), cv2.imdecode(np.frombuffer(base64.b64decode(d), np.uint8), 1)[..., ::-1])
            for ts, d in shots]
    return {"report": report, "pics": pics, "log": log, "errors": errors}


def flashes_seen(pics, a, b):
    """Run the flash detector on what the screen actually showed."""
    d, last = FlashDetector(config.load()["medium"]["flash"], 480), None
    for t, x in pics:
        if a <= t <= b and x.shape[0] > 100 and (last is None or t > last):
            d.update(t, x)
            last = t
    return d.peak


def near(pics, t):
    return min(pics, key=lambda p: abs(p[0] - t))[1]


OFF = {"modes": {k: "allow" for k in ("flash", "cuts", "motion", "split", "pitch", "screech", "loudness", "click", "overload")},
       "stopReplay": False, "waitForCheck": False}


async def main(out=None):
    results = {}

    def check(name, ok, detail=""):
        results[name] = bool(ok)
        print(("PASS " if ok else "FAIL ") + name, detail)

    def save(name, img):
        if out:
            cv2.imwrite(str(Path(out) / f"{name}.png"), img[..., ::-1])

    async with Engine(config.load(), load_model=False, data=tempfile.mkdtemp()).serve(), async_playwright() as p:
        ext = str(ROOT / "extension")
        ctx = await p.chromium.launch_persistent_context(
            tempfile.mkdtemp(), headless=True, channel="chromium",
            args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}",
                  "--autoplay-policy=no-user-gesture-required"])
        speech = clips.speech_like(6)

        r = await play(ctx, "flash-off", clips.flashing(), speech, OFF)
        before = flashes_seen(r["pics"], 2.5, 5)
        save("flash_before", max((x for t, x in r["pics"] if 3 <= t <= 4.5), key=np.mean))
        r = await play(ctx, "flash", clips.flashing(), speech)
        a = r["report"]["reel"]
        print(json.dumps({**a, "analysis": {k: v for k, v in a["analysis"].items() if k != "events"}}))
        after = flashes_seen(r["pics"], 2.5, 5)
        save("flash_after", max((x for t, x in r["pics"] if 3 <= t <= 4.5), key=np.mean))
        fps = sum(1 for t, _ in r["pics"] if 3 <= t <= 4.5) / 1.5
        check("streamed chunks are captured", a["captured"] and a["chunks"] > 5)
        check("extension reaches the engine", r["report"]["engine"]["connected"])
        check("analysis stays ahead of playback", (a["smallestLeadSeconds"] or 9) > 1, a["smallestLeadSeconds"])
        check("flashing removed on screen", before >= 4 and after == 0, f"{before}/s -> {after}/s at {fps:.0f} captures/s")
        check("page has no script errors", not r["errors"], r["errors"])
        ui = near(r["pics"], 3.5)[-16, -16]
        check("page buttons stay above the filter", ui[1] > 200 and ui[0] < 90, ui)

        stalled = []

        async def stall(page, t):                       # freeze the page just before the flashing
            if t > 2.62 and not stalled:
                stalled.append(t)
                await page.evaluate("()=>{const e=performance.now()+900;while(performance.now()<e);}")
        r = await play(ctx, "stall", clips.flashing(), speech, during=stall)
        after = flashes_seen(r["pics"], 2.5, 5)
        check("no flashing even if the browser stalls", stalled and after == 0, f"{after}/s, stalled at {stalled}")

        r = await play(ctx, "hold", clips.calm(), speech, query="gap=150")
        n = r["report"]["reel"]
        check("slow reel is held, then plays", n["heldMs"] > 100 and n["position"] > 2, n["heldMs"])

        r = await play(ctx, "split-off", clips.split_screen(), speech, OFF)
        off = near(r["pics"], 3)
        save("split_before", off)
        for mode in ("soften", "block"):
            r = await play(ctx, "split", clips.split_screen(), speech, {"modes": {"split": mode}})
            img = near(r["pics"], 3)
            save(f"split_{mode}", img)
            detail = lambda x: float(cv2.Laplacian(cv2.cvtColor(x, cv2.COLOR_RGB2GRAY), cv2.CV_64F).std())
            check(f"split-screen filler: {mode}", detail(img[250:440, 10:230]) < 0.5 * detail(off[250:440, 10:230])
                  and detail(img[60:230, 10:260]) > 0.8 * detail(off[60:230, 10:260]))

        r = await play(ctx, "motion", clips.zooming(), speech, {"modes": {"motion": "block"}})
        img = near(r["pics"], 3)
        save("motion_block", img)
        check("motion: picture shrinks", img[:60].mean() < 60 < img[200:280, 100:170].mean())

        r = await play(ctx, "cuts", clips.cuts(), clips.speech_like(8))
        save("cuts_soften", near(r["pics"], 3.3))
        check("cuts found", any(e["type"] == "cuts" for e in r["report"]["reel"]["analysis"]["events"]))

        r = await play(ctx, "plain", clips.flashing(), speech, query="plain=1")
        n = r["report"]["reel"]
        check("plain-file reel is analysed", n["analysis"] and any(e["type"] == "flash" for e in n["analysis"]["events"]),
              n["captureError"] or n["picture"])

        r = await play(ctx, "loop", clips.calm(3), clips.speech_like(3), query="loop=1", seconds=6)
        check("replay is stopped", r["log"][-1][0] == "pause", r["log"][-1])

        clicked = []

        async def click(page, t):
            if not clicked:
                clicked.append(1)
                await page.mouse.click(135, 400)
        r = await play(ctx, "clicks", clips.calm(), clips.with_clicks(6), query="sound=1", during=click)
        n = r["report"]["reel"]
        check("click filter loads under a strict page policy", n["sound"] == "on", n["sound"])
        check("clicks found", any(e["type"] == "click" for e in n["analysis"]["events"]))

        # Mark a missed moment, apply the suggestion, see the open reel change, undo it.
        few, seen = clips.cuts(8, every=1.1, start=2.0, end=5.4), {}

        async def review(page, t):
            if seen or t < 5.5:
                return
            seen["start"] = t
            await page.click("[data-reeldetox=mark]")
            await page.fill("#start", "2.2")
            await page.fill("#end", "5")
            await page.select_option("#verdict", "missed")
            await page.select_option("#effect", "cuts")
            await page.fill("#note", "Too many jumps")
            if out:
                await page.set_viewport_size({"width": 900, "height": 640})
                await page.screenshot(path=str(Path(out) / "panel.png"))
            await page.click("#save")
            seen["suggestion"] = await page.inner_text("#result strong", timeout=30000)
            if out:
                await page.screenshot(path=str(Path(out) / "panel_result.png"))
            await page.click("#result button:has-text('Apply')")
            await page.wait_for_selector("#result button:has-text('Undo')")
            await asyncio.sleep(2.5)
        r = await play(ctx, "mark", few, clips.speech_like(8), {"stopReplay": False}, during=review, seconds=14)
        check("mark gives a suggestion", "cuts needed: 5 cuts to 4 cuts" in seen.get("suggestion", ""), seen)
        check("applying it re-checks the open reel", [e["type"] for e in r["report"]["reel"]["analysis"]["events"]] == ["cuts"])

        sw = ctx.service_workers[0]
        page = await ctx.new_page()
        faults = []
        page.on("pageerror", lambda e: faults.append(str(e)))
        await page.goto(f"chrome-extension://{sw.url.split('/')[2]}/review.html")
        await page.wait_for_selector(".mark")
        for tab in ("marks", "look", "numbers", "rules"):
            await page.click(f"[data-tab={tab}]")
            await asyncio.sleep(0.2)
            if out:
                await page.screenshot(path=str(Path(out) / f"review_{tab}.png"), full_page=True)
        await page.click("#undo")
        await page.wait_for_selector("#msg:has-text('undone')")
        await page.click("[data-tab=numbers]")
        check("undo restores the number", await page.input_value("[aria-label='Rapid scene cuts: Cuts needed']") == "5")
        await page.click("[data-tab=look]")
        await page.evaluate("() => { const i = document.querySelector('#motionSize'); i.value = 60; i.dispatchEvent(new Event('input')); }")
        await asyncio.sleep(0.3)
        got = await sw.evaluate("chrome.storage.local.get('settings')")
        check("sliders save", got["settings"]["look"]["motionSize"] == 60)
        check("review page has no script errors", not faults, faults)
        await page.close()

        r = await play(ctx, "overload", clips.flashing(start=2, end=5), clips.with_screech(6, 2.5) + clips.with_tone(6, 4, .8),
                       {"modes": {"overload": "block"}}, seconds=7)
        o = r["report"]["reel"]["analysis"]["overload"]
        save("overload", r["pics"][-1][1])
        check("overload card stops the reel first", o and r["report"]["reel"]["position"] < o["at"] + 0.2,
              (o, r["report"]["reel"]["position"]))
        await ctx.close()
    failed = [k for k, v in results.items() if not v]
    print(f"\n{len(results) - len(failed)} of {len(results)} passed")
    return not failed


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None)) else 1)
