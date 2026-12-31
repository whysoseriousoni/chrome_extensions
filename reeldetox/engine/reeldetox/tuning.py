"""Your changes to detection numbers, kept apart from config.toml, with history."""
import copy
import json
import time
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent.parent / "data"

# effect -> [(key, label, unit, min, max, step towards MORE sensitive)]
PARAMS = {
    "flash": [("max_per_second", "Flashes allowed per second", "", 1, 5, -1),
              ("area", "Flashing area needed", "share", 0.04, 0.5, "x0.75")],
    "cuts": [("count", "Cuts needed", "cuts", 2, 15, -1),
             ("window", "Within", "s", 4, 20, 2)],
    "motion": [("speed", "Movement speed", "widths/s", 0.2, 3, "x0.87"),
               ("zoom", "Zoom speed", "per s", 0.1, 3, "x0.87"),
               ("shake", "Shakes", "per s", 2, 15, -1)],
    "split": [("seam", "Dividing line needed", "share", 0.3, 0.95, -0.05)],
    "pitch": [("prominence_db", "How far the tone stands out", "dB", 8, 40, -2),
              ("min_ms", "Shortest tone", "ms", 40, 600, "x0.75")],
    "screech": [("share", "Harsh share of the sound", "share", 0.2, 0.9, -0.04),
                ("min_ms", "Shortest screech", "ms", 40, 600, "x0.75")],
    "loudness": [("jump_db", "Jump in loudness", "dB", 5, 25, -1),
                 ("floor_dbfs", "Quietest peak that counts", "dBFS", -36, -6, -2)],
    "click": [("rise_db", "How sharply it jumps", "dB", 6, 32, -2),
              ("stand_out_db", "How far it stands out", "dB", 2, 24, -2),
              ("max_ms", "Longest click", "ms", 5, 40, 3),
              ("repeats", "Clicks needed within 5 s", "", 1, 10, -1)],
}
STEPS = {"small": 2, "medium": 4, "large": 8}
POLICY = {"mode": "ask", "maxStep": "medium", "locked": []}


def step(value, spec, n, more):
    """Move a value n steps; more=True catches more, False catches less."""
    lo, hi, s = spec[3], spec[4], spec[5]
    if isinstance(s, str):
        f = float(s[1:])
        v = value * (f if more else 1 / f) ** n
    else:
        v = value + (s if more else -s) * n
    v = min(hi, max(lo, v))
    whole = isinstance(value, int) or spec[0] in ("max_per_second", "count", "shake", "repeats")
    return int(round(v)) if whole else round(v, 3)


class Tuning:
    def __init__(self, folder=None):
        self.path = Path(folder or DATA) / "tuning.json"
        d = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        self.over = d.get("overrides", {})
        self.policy = {**POLICY, **d.get("policy", {})}
        self.history = d.get("history", [])

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"overrides": self.over, "policy": self.policy,
                                   "history": self.history[-200:]}, indent=1), "utf-8")
        tmp.replace(self.path)

    def apply(self, cfg):
        out = copy.deepcopy(cfg)
        for level, effects in self.over.items():
            for effect, values in effects.items():
                out[level][effect].update(values)
        return out

    def set_policy(self, p):
        if p.get("mode") in ("ask", "auto", "manual"):
            self.policy["mode"] = p["mode"]
        if p.get("maxStep") in STEPS:
            self.policy["maxStep"] = p["maxStep"]
        if isinstance(p.get("locked"), list):
            self.policy["locked"] = [e for e in p["locked"] if e in PARAMS]
        self.save()

    def change(self, cfg, level, effect, values, why, by, mark=None):
        """Set detection numbers. Returns the history entry."""
        specs = {s[0]: s for s in PARAMS[effect]}
        now = self.apply(cfg)[level][effect]
        changes = []
        for key, v in values.items():
            s = specs[key]
            v = step(float(v), (s[0], 0, 0, s[3], s[4], 0), 0, True)
            if v != now[key]:
                changes.append({"key": key, "label": s[1], "unit": s[2], "from": now[key], "to": v})
                self.over.setdefault(level, {}).setdefault(effect, {})[key] = v
        if not changes:
            return None
        return self.log({"kind": "threshold", "level": level, "effect": effect,
                         "changes": changes, "why": why, "by": by, "mark": mark})

    def log(self, entry):
        entry = {"id": f"h{int(time.time() * 1000)}{len(self.history)}", "at": time.time(), **entry}
        self.history.append(entry)
        self.save()
        return entry

    def undo(self):
        """Take back the most recent change. Returns it, or None."""
        if not self.history:
            return None
        h = self.history.pop()
        if h["kind"] == "threshold":
            for c in h["changes"]:
                self.over.setdefault(h["level"], {}).setdefault(h["effect"], {})[c["key"]] = c["from"]
        self.save()
        return h

    def reset(self):
        self.over = {}
        self.log({"kind": "reset", "why": "Detection numbers set back to the originals", "by": "you", "changes": []})
        self.history = self.history[-1:]
        self.save()
