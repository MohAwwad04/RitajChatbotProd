import json, re, sys
from ritaj import bootstrap, api
from starlette.testclient import TestClient
bootstrap.initialize()
c = TestClient(api.app, raise_server_exceptions=False)
ar = lambda q: bool(re.search(r"[؀-ۿ]", q))
for name in sys.argv[2:]:
    rows = json.load(open(f"{sys.argv[1]}/{name}.json"))
    out, tally = [], {}
    for r in rows:
        resp = c.post("/chat", json={"message": r["q"], "client": "routing-eval", "session_id": "re-" + r["id"]})
        j = resp.json() if resp.status_code == 200 else {}
        got = (j.get("navigation") or {}).get("id")
        ok = got in r["expect"] or (got is None and "site-map" in r["expect"])
        res = "right" if ok else ("error" if resp.status_code != 200 else ("sitemap" if got in ("site-map", None) else "WRONG"))
        out.append({**r, "got": got, "status": resp.status_code, "result": res})
        key = (r["kind"], "ar" if ar(r["q"]) else "en"); tally.setdefault(key, {}).setdefault(res, 0); tally[key][res] += 1
    json.dump(out, open(f"{sys.argv[1]}/app_{name}.json", "w"), ensure_ascii=False, indent=1)
    print(f"== {name}: right {sum(o['result']=='right' for o in out)}/{len(out)} | WRONG {sum(o['result']=='WRONG' for o in out)} | errors {sum(o['result']=='error' for o in out)}")
    for k in sorted(tally): print("    ", k, tally[k])
    for o in out:
        if o["result"] == "WRONG": print("     WRONG", o["id"], o["q"], "->", o["got"], "want", o["expect"])
