"""Marked moments, and suggestions that are tested before you see them.

A mark says "this should (not) have been filtered". The reel is stored on this PC
so any change can be replayed against every mark you ever made.

    python -m reeldetox.review          check all marks against the current settings
"""
import hashlib
import itertools
import json
import shutil
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

from . import config
from .detectors.audio import AudioDetector
from .detectors.cuts import CutDetector
from .detectors.flash import FlashDetector
from .detectors.motion import MotionDetector
from .detectors.split import SplitDetector
from .pipeline import Session
from .tuning import DATA, PARAMS, STEPS, Tuning, step

SOUND = ("pitch", "screech", "loudness", "click")
NAMES = {"flash": "Flashing lights", "cuts": "Rapid scene cuts", "motion": "Zooming and shaking",
         "split": "Split-screen filler", "pitch": "High-pitched sound", "screech": "Screeching",
         "loudness": "Sudden loud sounds", "click": "Clicks and ticks"}
VERDICTS = {"missed": "should have been filtered", "wrong": "should not have been filtered",
            "weak": "was filtered too weakly", "strong": "was filtered too strongly",
            "good": "was filtered just right", "idea": "idea for something new"}


class Clip(Session):
    """A decoded reel: small frames and audio kept in memory for quick re-checks."""

    def __init__(self, cfg):
        super().__init__(cfg)
        self.items = {"video": [], "audio": []}

    def _run(self, kind, items, offset, on_progress):
        for t, x in items:
            t = None if t is None else t + offset
            if kind == "video":
                if self.v_until is not None and t <= self.v_until + 1e-3:
                    continue
                self.v_until = t
            self.items[kind].append((t, x))


def detect(clip, effect, c, classifier=None, min_p=0.55, trace=False):
    """Run one detector over a stored reel. Returns (events, measurements)."""
    if effect in SOUND:
        d = AudioDetector(c, only=(effect,))
        d.trace = [] if trace else None
        for t, x in clip.items["audio"]:
            d.update(t, x)
        d.flush()
        return [e for e in d.events() if e["type"] == effect], d.trace
    frames = clip.items["video"]
    if effect in ("flash", "cuts"):
        d = (FlashDetector if effect == "flash" else CutDetector)(c[effect])
        d.trace = [] if trace else None
        for t, x in frames:
            d.update(t, x)
        return d.events(), d.trace
    m = MotionDetector(c["motion"])
    d = m if effect == "motion" else SplitDetector(c["split"], classifier, min_p)
    d.trace = [] if trace else None
    for t, x in frames:
        m.update(t, x)
        if effect == "split":
            d.update(t, x, m.flow)
    return d.events(), d.trace


def seconds(events):
    return round(sum(e["end"] - e["start"] for e in events), 2)


def overlap(events, a, b):
    return sum(max(0.0, min(b, e["end"]) - max(a, e["start"])) for e in events) / max(b - a, 0.05)


def satisfied(mark, events):
    a, b = mark["start"], mark["end"]
    if mark["verdict"] == "missed":
        if mark["effect"] in SOUND:
            return overlap(events, a - 0.05, b + 0.05) > 0
        return overlap(events, a, b) >= 0.4
    if mark["verdict"] == "wrong":
        return overlap(events, a, b) < 0.05
    if mark["verdict"] == "good":
        was, now = mark["baseline"].get(mark["_effect"], 0), seconds(events)
        return abs(now - was) <= max(0.4, 0.2 * was)
    return True


class Review:
    def __init__(self, base_cfg, tuning, folder=None, classifier=None):
        self.base, self.tuning, self.classifier = base_cfg, tuning, classifier
        self.root = Path(folder or DATA)
        self.lock = threading.RLock()
        self.clips = OrderedDict()
        self.cache = {}
        self.marks = OrderedDict()
        for p in sorted((self.root / "marks").glob("*.json")):
            m = json.loads(p.read_text("utf-8"))
            self.marks[m["id"]] = m

    # ---- storage
    def _save(self, m):
        d = self.root / "marks"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{m['id']}.json").write_text(json.dumps(m, indent=1), "utf-8")

    def _store_reel(self, session):
        blobs = list(session.blobs)
        h = hashlib.sha256()
        for b in blobs:
            h.update(b[3])
        name = h.hexdigest()[:12]
        d = self.root / "reels" / name
        if not d.exists():
            tmp = d.with_name(name + ".part")
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            index = {}
            for kind, mime, offset, blob in blobs:
                e = index.setdefault(kind, {"file": f"{kind}.mp4", "mime": mime, "offset": offset})
                with open(tmp / e["file"], "ab") as f:
                    f.write(blob)
            (tmp / "index.json").write_text(json.dumps(index), "utf-8")
            tmp.rename(d)
        return name

    def clip(self, reel):
        if reel in self.clips:
            self.clips.move_to_end(reel)
            return self.clips[reel]
        d = self.root / "reels" / reel
        index = json.loads((d / "index.json").read_text("utf-8"))
        c = Clip(self.base).replay([(k, e["mime"], e["offset"], (d / e["file"]).read_bytes())
                                    for k, e in index.items()])
        c.blobs = []
        self.clips[reel] = c
        while len(self.clips) > 8:
            self.clips.popitem(last=False)
        return c

    # ---- evaluation
    def events(self, reel, effect, level_cfg):
        key = (reel, effect, json.dumps(level_cfg[effect], sort_keys=True))
        if key not in self.cache:
            if len(self.cache) > 4000:
                self.cache.clear()
            self.cache[key] = detect(self.clip(reel), effect, level_cfg, self.classifier,
                                     self.base["gameplay_model"]["min_probability"])[0]
        return self.cache[key]

    def _related(self, effect, level):
        """Every (mark, effect) pair a change to this effect could upset."""
        for m in self.marks.values():
            if not m.get("reel") or m["level"] != level:
                continue
            if m["verdict"] == "good" or (m["effect"] == effect and m["verdict"] in ("missed", "wrong")):
                yield {**m, "_effect": effect}

    def suggest(self, mark):
        effect, verdict, level = mark["effect"], mark["verdict"], mark["level"]
        if verdict in ("weak", "strong"):
            return mark.get("look") or {"kind": "none", "reason": "This filter has no strength setting left to change."}
        if verdict == "good":
            return {"kind": "none", "reason": "Saved as a good example. Future suggestions are checked against it."}
        if verdict == "idea" or effect not in PARAMS:
            return {"kind": "code", "reason": "This needs a new or changed detector, not just different numbers."}
        if not mark.get("reel"):
            return {"kind": "none", "reason": "The reel could not be stored, so changes cannot be tested on it."}
        if effect in self.tuning.policy["locked"]:
            return {"kind": "none", "reason": f"{NAMES[effect]} is locked in your change rules."}
        cfg = self.tuning.apply(self.base)[level]
        measured = self.measure(mark, cfg)
        if satisfied(mark, self.events(mark["reel"], effect, cfg)):
            if verdict == "missed" and mark.get("mode") == "allow":
                return {"kind": "mode", "effect": effect, "from": "allow", "to": "soften", "measured": measured,
                        "reason": "It was detected, but this effect is set to Allow."}
            return {"kind": "none", "measured": measured, "reason": "The current settings already handle this moment."}
        return {**self._search(mark, cfg), "measured": measured}

    def _search(self, mark, cfg):
        effect, more = mark["effect"], mark["verdict"] == "missed"
        specs, now = PARAMS[effect], cfg[effect]
        related = list(self._related(effect, mark["level"]))
        others = [m for m in related if m["id"] != mark["id"]]
        before = {m["id"]: satisfied(m, self.events(m["reel"], effect, cfg)) for m in others}
        reels = {m["reel"] for m in self.marks.values() if m.get("reel")}
        old = sum(seconds(self.events(r, effect, cfg)) for r in reels)
        limit = STEPS[self.tuning.policy["maxStep"]]
        best, tried, beyond = None, 0, None
        for n in range(1, max(STEPS.values()) + 1):
            # One number first, then pairs, then all together.
            groups = [g for size in range(1, len(specs) + 1) for g in itertools.combinations(specs, size)]
            found = []
            for g in groups:
                values = {s[0]: step(now[s[0]], s, n, more) for s in g}
                values = {k: v for k, v in values.items() if v != now[k]}
                if len(values) < len(g):
                    continue
                tried += 1
                trial = {**cfg, effect: {**now, **values}}
                if satisfied(mark, self.events(mark["reel"], effect, trial)):
                    found.append((values, trial, len(g)))
                    if len(found) >= 3:
                        break
            for values, trial, size in found:
                if n > limit:
                    beyond = beyond or values
                    continue
                broken = [m["id"] for m in others
                          if before[m["id"]] and not satisfied(m, self.events(m["reel"], effect, trial))]
                new = sum(seconds(self.events(r, effect, trial)) for r in reels)
                rank = (len(broken), size, abs(new - old))
                if best is None or rank < best[0]:
                    best = (rank, values, broken, new)
            if (best and best[0][0] == 0) or beyond:
                break
        if best:
            _, values, broken, new = best
            label = {s[0]: s for s in specs}
            return {"kind": "threshold", "effect": effect, "level": mark["level"], "tried": tried,
                    "changes": [{"key": k, "label": label[k][1], "unit": label[k][2], "from": now[k], "to": v}
                                for k, v in values.items()],
                    "broken": broken, "checkedMarks": len(others), "checkedReels": len(reels),
                    "filteredBefore": round(old, 1), "filteredAfter": round(new, 1)}
        if beyond:
            return {"kind": "code", "tried": tried, "beyond": beyond,
                    "reason": "Only a bigger change than your limit would fix this. Raise the limit, or have the detector improved."}
        return {"kind": "code", "tried": tried,
                "reason": f"None of the {tried} settings tried would fix this. The detector itself needs improving."}

    def measure(self, mark, cfg):
        """What the detector saw in the marked span, next to each limit."""
        effect = mark["effect"]
        _, trace = detect(self.clip(mark["reel"]), effect, cfg, self.classifier, trace=True)
        after = cfg["cuts"]["window"] if effect == "cuts" else 0.1      # cuts are counted over a window
        inside = [v for t, v in trace or [] if mark["start"] - 0.1 <= t <= mark["end"] + after]
        out = []
        for key, label, unit, *_ in PARAMS[effect]:
            vals = [v[key] for v in inside if key in v]
            if vals:
                seen = min(vals) if key == "max_ms" else max(vals)
                out.append({"key": key, "label": label, "unit": unit, "seen": round(float(seen), 2), "limit": cfg[effect][key]})
        return out

    # ---- actions
    def add(self, m, session):
        with self.lock:
            now = time.time()
            mark = {"id": time.strftime("%Y%m%d-%H%M%S-", time.localtime(now)) + f"{int(now * 1000) % 1000:03d}",
                    "at": now, "effect": m.get("effect"), "verdict": m["verdict"], "note": str(m.get("note", ""))[:2000],
                    "start": round(max(0.0, float(m["start"])), 2), "end": round(float(m["end"]), 2),
                    "level": m["level"], "mode": m.get("mode"), "page": str(m.get("page", ""))[:200],
                    "look": m.get("look"), "status": "new", "reel": None}
            if mark["verdict"] not in VERDICTS:
                raise ValueError("unknown verdict")
            if mark["effect"] not in PARAMS:
                mark["effect"] = None
                mark["verdict"] = mark["verdict"] if mark["verdict"] in ("good", "idea") else "idea"
            if mark["end"] <= mark["start"]:
                raise ValueError("The end must be after the start.")
            if session is not None and session.complete_copy:
                mark["reel"] = self._store_reel(session)
            if mark["verdict"] == "good":
                if not mark["reel"]:
                    raise ValueError("This reel could not be stored, so it cannot serve as an example.")
                cfg = self.tuning.apply(self.base)[mark["level"]]
                mark["baseline"] = {e: seconds(self.events(mark["reel"], e, cfg)) for e in PARAMS}
            self.marks[mark["id"]] = mark
            self._save(mark)
            return self.refresh(mark["id"])

    def refresh(self, mark_id):
        with self.lock:
            m = self.marks[mark_id]
            m["suggestion"] = s = self.suggest(m)
            m["status"] = {"code": "needs code", "none": "saved"}.get(s["kind"], "suggested")
            auto = self.tuning.policy["mode"] == "auto"
            if auto and s["kind"] in ("threshold", "look", "mode") and not s.get("broken") \
                    and m["effect"] not in self.tuning.policy["locked"]:
                self.accept(mark_id, by="automatic")
            self._save(m)
            return m

    def accept(self, mark_id, by="you"):
        with self.lock:
            m = self.marks[mark_id]
            s = m["suggestion"]
            why = f"{NAMES[m['effect']]} {VERDICTS[m['verdict']]}"
            if s["kind"] == "threshold":
                self.tuning.change(self.base, s["level"], s["effect"], {c["key"]: c["to"] for c in s["changes"]}, why, by, mark_id)
            elif s["kind"] in ("look", "mode"):
                self.tuning.log({"kind": s["kind"], "effect": m["effect"], "why": why, "by": by, "mark": mark_id,
                                 "changes": [{k: s.get(k) for k in ("key", "label", "unit", "from", "to")}]})
            else:
                raise ValueError("There is nothing to apply for this mark.")
            m["status"] = "applied"
            self._save(m)
            return m

    def undo(self):
        with self.lock:
            h = self.tuning.undo()
            if h and h.get("mark") in self.marks:
                m = self.marks[h["mark"]]
                m["status"] = "suggested"
                self._save(m)
            return h

    def dismiss(self, mark_id):
        with self.lock:
            self.marks[mark_id]["status"] = "dismissed"
            self._save(self.marks[mark_id])

    def delete(self, mark_id):
        with self.lock:
            m = self.marks.pop(mark_id)
            (self.root / "marks" / f"{mark_id}.json").unlink(missing_ok=True)
            (self.root / "briefs" / f"{mark_id}.md").unlink(missing_ok=True)
            reel = m.get("reel")
            if reel and not any(x.get("reel") == reel for x in self.marks.values()):
                self.clips.pop(reel, None)
                shutil.rmtree(self.root / "reels" / reel, ignore_errors=True)

    def check_all(self):
        """(mark, effect, passes) for every mark that can be tested."""
        cfg = self.tuning.apply(self.base)
        for m in self.marks.values():
            if not m.get("reel"):
                continue
            effects = PARAMS if m["verdict"] == "good" else [m["effect"]] if m["verdict"] in ("missed", "wrong") else []
            for e in effects:
                yield m, e, satisfied({**m, "_effect": e}, self.events(m["reel"], e, cfg[m["level"]]))

    def brief(self, mark_id):
        """A task description for a coding assistant. Also saved in data/briefs."""
        with self.lock:
            m = self.marks[mark_id]
            s, effect = m.get("suggestion") or {}, m["effect"]
            where = {"flash": "flash.py", "cuts": "cuts.py", "motion": "motion.py", "split": "split.py"}
            lines = [f"# ReelDetox change request {m['id']}", "", "## What I marked", "",
                     f"- Effect: {NAMES.get(effect, 'something new')}",
                     f"- Verdict: this moment {VERDICTS[m['verdict']]}" if effect else f"- Type: {VERDICTS[m['verdict']]}",
                     f"- Time in the reel: {m['start']:.2f} s to {m['end']:.2f} s",
                     f"- Sensitivity: {m['level']}", f"- My note: {m['note'] or '(none)'}", ""]
            if s.get("measured"):
                lines += ["## What the detector measured there", "", "| Measure | Highest seen | Limit now |", "|---|---|---|"]
                lines += [f"| {x['label']} (`{x['key']}`) | {x['seen']} {x['unit']} | {x['limit']} {x['unit']} |" for x in s["measured"]]
                lines += ["", "For `max_ms` the value shown is the shortest seen.", ""]
            if s.get("reason"):
                lines += ["## Automatic tuning", "", s["reason"]]
                if s.get("beyond"):
                    lines.append(f"Values that would work but exceed my limit: `{json.dumps(s['beyond'])}`")
                lines.append("")
            if effect and m.get("reel"):
                cfg = self.tuning.apply(self.base)[m["level"]]
                ev = self.events(m["reel"], effect, cfg)
                lines += ["## What it reports for this reel now", "", "```json",
                          json.dumps([{k: v for k, v in e.items() if k != "times"} for e in ev][:20]), "```", ""]
            lines += ["## Where to work", "",
                      f"- Detector: `engine/reeldetox/detectors/{where.get(effect, 'audio.py' if effect else '')}`",
                      "- Thresholds: `engine/config.toml` and `PARAMS` in `engine/reeldetox/tuning.py`",
                      "- Filters in the browser: `extension/effects.js`, `renderer.js`, `sound.js`, `click-filter.js`"]
            if m.get("reel"):
                lines.append(f"- Saved reel: `data/reels/{m['reel']}/` (stays on this PC)")
            lines += ["", "## Done when", "",
                      "1. `python -m reeldetox.review`, run in `engine`, shows every mark as PASS, including this one.",
                      "2. `python -m pytest tests` passes, with a new test for this case using a synthetic clip.",
                      "3. Detectors keep their `update()` and `events()` interface.",
                      "4. Show me the diff before changing anything outside the files above.", ""]
            text = "\n".join(lines)
            d = self.root / "briefs"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{m['id']}.md").write_text(text, "utf-8")
            return text

    def state(self):
        with self.lock:
            cfg = self.tuning.apply(self.base)
            return {"marks": sorted(self.marks.values(), key=lambda m: -m["at"]),
                    "policy": self.tuning.policy, "history": self.tuning.history[::-1][:50],
                    "numbers": {lv: {e: {s[0]: cfg[lv][e][s[0]] for s in ps} for e, ps in PARAMS.items()} for lv in config.LEVELS},
                    "defaults": {lv: {e: {s[0]: self.base[lv][e][s[0]] for s in ps} for e, ps in PARAMS.items()} for lv in config.LEVELS},
                    "params": {e: [{"key": s[0], "label": s[1], "unit": s[2], "min": s[3], "max": s[4],
                                    "moreIsLower": not (isinstance(s[5], (int, float)) and s[5] > 0)} for s in ps]
                               for e, ps in PARAMS.items()},
                    "folder": str(self.root)}


def main():
    cfg = config.load()
    r = Review(cfg, Tuning())
    bad = n = 0
    for m, effect, ok in r.check_all():
        n += 1
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {m['id']}  {NAMES[effect]}, {m['start']:.2f}-{m['end']:.2f} s: {VERDICTS[m['verdict']]}")
    print(f"\n{n - bad} of {n} checks passed" if n else "No marks with a stored reel yet.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
