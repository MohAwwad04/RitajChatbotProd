import json, sys
from ritaj import bootstrap, retrieve as R, intent, bm25, navigation, guardrails, api, runtime_config
from ritaj.retrieve import query_language
bootstrap.initialize()
S, name = sys.argv[1], sys.argv[2]
rows = json.load(open(f"{S}/{name}.json"))
reg = navigation.load_registry()
by_src = {}
for a in reg.values():
    if a.enabled:
        for s in a.source_ids: by_src.setdefault(s, []).append(a.id)
corpus = bm25.corpus()
cand_n = min(runtime_config.get("candidates"), 5)
out = []
for r in rows:
    q = r["q"]; lang = query_language(q)
    scope = guardrails.check_scope(q)["allowed"]
    alias = navigation.resolve(q, None, lang)
    alias_id = alias["id"] if alias and alias.get("matched") == "intent" else None
    trigger = bool(api._ROUTE_QUESTION.search(q))
    queries = intent.queries_for(q, lang)
    fused = R._rrf(R.recall_rankings(q, cand_n, queries), cand_n)
    chunks = [corpus[i] for i in fused if i in corpus and R._visible(corpus[i][1])]
    rer = R._rerank_over(q, queries, chunks)
    raw = {p[1].get("source"): s for p, s in rer}
    cands = []
    for p in chunks:   # recall order
        src = p[1].get("source"); acts = by_src.get(src, [])
        act = acts[0] if len(acts) == 1 else None
        cands.append({"src": src, "action": act, "raw": raw[src],
                      "pen": R._language_penalty(p[1], lang),
                      "topic": bool(act) and navigation._source_topic_match(q, reg[act], reg),
                      "agree": bool(act) and navigation._intent_agrees(q, reg[act]),
                      "conflict": bool(act) and navigation._intent_conflicts(q, reg[act])})
    out.append({**r, "scope": scope, "alias": alias_id, "trigger": trigger, "cands": cands})
json.dump(out, open(f"{S}/feat_{name}.json", "w"), ensure_ascii=False)
print("features:", name, len(out))
