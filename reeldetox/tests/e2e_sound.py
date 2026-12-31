"""Plays reels through the real sound filters in Chrome and measures the output."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "tests")]
from playwright.async_api import async_playwright       # noqa: E402

import clips                                            # noqa: E402
from reeldetox import config                            # noqa: E402
from reeldetox.pipeline import Session                  # noqa: E402

JS = """async ([mode, events, a, b, worklet]) => {
  const code = URL.createObjectURL(new Blob([worklet], {type: 'text/javascript'}));
  globalThis.chrome = {runtime: {getURL: () => code}};       // the extension supplies this file itself
  const v = document.querySelector('video');
  v.src = URL.createObjectURL(await (await fetch('/a.mp4')).blob());
  await v.play();
  const s = new RdSound(v); for (let i = 0; i < 50 && !s.connect(); i++) await new Promise(r => setTimeout(r, 40));
  const an = new AnalyserNode(rdAudioContext, {fftSize: 2048}); s.nodes.gain.connect(an);
  v.currentTime = a - 1.2;
  const modes = Object.fromEntries(['flash','cuts','motion','split','pitch','screech','loudness','click'].map(k => [k, mode]));
  const buf = new Float32Array(2048), spec = new Float32Array(1024); let top = 0, peak = 0, quiet = [], hi = -200;
  while (v.currentTime < b + 0.7 && !v.ended) {
    const t = v.currentTime; s.apply(rdTargets(events, t, modes, true).sound);
    an.getFloatTimeDomainData(buf); const r = Math.sqrt(buf.reduce((x, y) => x + y * y, 0) / buf.length);
    an.getFloatFrequencyData(spec);
    if (t > a - 0.02 && t < b) { peak = Math.max(peak, r); for (const x of buf) top = Math.max(top, Math.abs(x)); for (let i = 60; i < 400; i++) hi = Math.max(hi, spec[i]); }
    if (t > a - 1 && t < a - 0.2) quiet.push(r);
    await new Promise(r => setTimeout(r, 8));
  }
  return {top: 20 * Math.log10(top), status: s.status, peak: 20 * Math.log10(peak), before: 20 * Math.log10(Math.max(...quiet)), hi};
}"""


async def main():
    ok = True
    scripts = "".join(f"<script>{(ROOT / 'extension' / f).read_text(encoding='utf-8')}</script>"
                      for f in ("settings.js", "effects.js", "sound.js"))
    cases = {"loudness": (clips.with_loud(6), 3.0, 3.5, "peak", 9),
             "pitch": (clips.with_tone(6), 2.0, 3.0, "hi", 12),
             "screech": (clips.with_screech(6), 3.0, 3.8, "hi", 8),
             "click": (clips.with_clicks(6), 2.0, 3.55, "top", 12)}
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True, channel="chromium")
        for kind, (x, start, end, key, need) in cases.items():
            s = Session(config.load())
            data = clips.audio_mp4(x)
            s.feed("a", "audio/mp4", data)
            s.finish()
            events = s.snapshot()["events"]
            res = {}
            for mode in ("allow", "soften", "block"):
                page = await b.new_page()

                async def route(r):
                    if r.request.url.endswith("a.mp4"):
                        await r.fulfill(body=data, content_type="audio/mp4")
                    else:
                        await r.fulfill(body=f"<!doctype html><video playsinline></video>{scripts}", content_type="text/html")
                await page.route("**/*", route)
                await page.goto("https://reel.test/")
                await page.mouse.click(5, 5)
                res[mode] = await page.evaluate(JS, [
                    mode, json.loads(json.dumps(events)), start, end, (ROOT / "extension" / "click-filter.js").read_text("utf-8")])
                await page.close()
            cut = {m: round(res["allow"][key] - res[m][key], 1) for m in ("soften", "block")}
            same = max(abs(res["allow"]["before"] - res[m]["before"]) for m in ("soften", "block"))
            good = cut["soften"] >= need and cut["block"] >= cut["soften"] - 0.5 and same < 3
            ok &= good
            print("PASS" if good else "FAIL", kind, f"reduced by {cut['soften']} dB (soften), {cut['block']} dB (block);"
                  f" sound before it changed by {same:.1f} dB")
        await b.close()
    return ok


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
