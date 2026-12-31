def merge(spans, gap):
    """Merge (start, end, severity) spans closer than `gap` seconds."""
    out = []
    for s, e, v in sorted(spans):
        if out and s <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], e)
            out[-1][2] = max(out[-1][2], v)
        else:
            out.append([s, e, v])
    return out


def event(kind, start, end, severity, **params):
    return {"type": kind, "start": round(float(max(0.0, start)), 3), "end": round(float(end), 3),
            "severity": round(float(severity), 2), **params}
