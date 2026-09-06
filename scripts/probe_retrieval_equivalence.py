#!/usr/bin/env python3
"""Does the intent layer actually change which source the QA variants retrieve?

A PROBE, not a gate. It is not wired into CI and it must not be: it needs a
model and an index, and — more importantly — its answer today comes from the
quarantined development corpus, which is not the release corpus and never will
be. Its documents are off-domain, several sections are marked SAMPLE, and its
chunks carry no language or provenance metadata.

So this is suggestive, not evidence about the shipped product. What it CAN show
is whether the mechanism moves retrieval at all, and in which direction — which
is how the first version of the Phase 3 fix was caught doing nothing. See
`data/qa/runs/2026-08-25-dev-corpus-retrieval-probe.yaml` for that result and
what it does and does not support.

DO NOT TUNE AGAINST THIS. `min_relevance`, the language penalty and top-k are
calibrated on the approved corpus with a held-out AR/EN set (plan, Phase 3), and
fitting them to the same six questions the fix was written for is selection
leakage.

Run:
    QDRANT_MODE=embedded QDRANT_PATH=/tmp/probe-qdrant QDRANT_URL= \
      python scripts/probe_retrieval_equivalence.py
"""
import os, sys
os.environ.setdefault("STARTUP_INIT", "0")
os.environ.setdefault("ENVIRONMENT", "development")
sys.path.insert(0, "src")

from ritaj import bm25, ingest, intent, retrieve, viz

print("building the development index...")
n = ingest.build_from_directory("data/quarantine")
print(f"  {n} chunks\n")

GROUPS = {
    "admission-apply": [
        "كيف أسجّل بالجامعة؟",
        "كيف اسجل ببيرزيت؟",
        "How do I register at Birzeit University?",
        "How do I apply to Birzeit University?",
    ],
    "new-student-exams": [
        "هل يوجد امتحانات للطلبة الجدد؟",
        "في امتحانات للجداد في الجامعة؟",
    ],
}

def top_source(question, use_intent):
    if use_intent:
        hits = retrieve.retrieve(question, k=1)
    else:
        # The old funnel: one query, the student's raw words.
        candidates = 20
        fused = retrieve._rrf(
            [retrieve._dense(question, candidates), bm25.search(question, candidates)],
            candidates)
        corpus = bm25.corpus()
        chunks = [corpus[i] for i in fused if i in corpus]
        from ritaj.rerank import rerank_scored
        reranked = rerank_scored(question, chunks, len(chunks))
        floor = __import__("ritaj.runtime_config", fromlist=["get"]).get("min_relevance")
        kept = [(p, s) for p, s in reranked if s >= floor]
        hits = [p for p, _ in kept[:1]]
    return hits[0][1].get("source") if hits else None

for group, questions in GROUPS.items():
    print(f"=== {group} ===")
    before, after = [], []
    for q in questions:
        b = top_source(q, False)
        a = top_source(q, True)
        before.append(b); after.append(a)
        flag = " " if b == a else "*"
        print(f" {flag} {q}")
        print(f"     before: {b}")
        print(f"     after:  {a}")
    print(f"  distinct sources before: {len(set(before))}  ({sorted(set(map(str, before)))})")
    print(f"  distinct sources after:  {len(set(after))}  ({sorted(set(map(str, after)))})")
    print(f"  abstentions before: {before.count(None)}  after: {after.count(None)}")
    print()
