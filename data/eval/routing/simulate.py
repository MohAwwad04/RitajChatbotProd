import json, itertools, sys
def decide(f, gate, tau, topic, pick):
    if f["alias"]: return f["alias"]
    if not f["scope"]: return None
    if gate and not f["trigger"]: return "site-map"
    cs = [dict(c, s=c["raw"] - c["pen"]) for c in f["cands"]]
    if not cs: return "site-map"
    c = max(cs, key=lambda c: c["s"]) if pick == "rerank" else cs[0]
    if c["s"] < tau or not c["action"]: return "site-map"
    if c.get("conflict"): return "site-map"
    if topic and not (c["topic"] or c["agree"]): return "site-map"
    return c["action"]
def score(feats, cfg):
    right = wp = wn = 0
    for f in feats:
        got = decide(f, *cfg)
        if got in f["expect"] or (got is None and "site-map" in f["expect"]): right += 1
        elif got not in ("site-map", None):
            if f["kind"] == "negative": wn += 1
            else: wp += 1
    return right, wp, wn
GRID = list(itertools.product([True, False], [0.5, 0.3, 0.2, 0.1, 0.05, 0.02, 0.01], [True, False], ["rerank", "recall"]))
