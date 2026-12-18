"""Retrieval measurement, separate from final answers.

eval/retrieval_set.jsonl holds 32 questions (worded differently from the documents) with the file and clause that
decide each one, across every kind of source. For each question we check whether a deciding chunk is retrieved:
  A. raw BM25 over every chunk (no status/role filter, no authority weighting)      recall@1, recall@5
  B. production search: status/role filter + authority weighting (index.search)       recall@1, recall@5
  C. what the model would read in rag(): context recall with and without linked-clause expansion
     (endorsements amending a section, cross-references, definitions)
Run: python eval/retrieval_eval.py
"""
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ["LANGSMITH_TRACING"] = "false"

from answer import entities, rag_context  # noqa: E402
from index import tokenize  # noqa: E402
from kb import KB  # noqa: E402

kb = KB(os.environ.get("DATA_DIR", os.path.join(ROOT, "data")))
USER = {"id": "ST-031", "role": "claims_manager"}
rows = [json.loads(l) for l in open(os.path.join(ROOT, "eval", "retrieval_set.jsonl"))]


def hit(c, gold):
    return any(f.lower() in c["file"].lower() and loc.lower() in c["locator"].lower() for f, loc in gold)


def raw_bm25(q, k):
    scores = kb.index.bm25.get_scores(tokenize(q))
    order = sorted(range(len(scores)), key=lambda i: -scores[i])[:k]
    return [kb.index.chunks[i] for i in order if scores[i] > 0]


res = defaultdict(lambda: defaultdict(list))
for r in rows:
    q, g, t = r["q"], r["gold"], r["type"]
    a = raw_bm25(q, 5)
    b = [c for _, c in kb.index.search(q, USER["role"], k=5)]
    for name, ranked in (("A raw BM25", a), ("B production search", b)):
        res[name]["@1"].append((t, any(hit(c, g) for c in ranked[:1])))
        res[name]["@5"].append((t, any(hit(c, g) for c in ranked[:5])))
    e = entities(q)
    for link in (False, True):
        ctx = rag_context(kb, q, USER, e, link=link)[0]
        res["C context " + ("with" if link else "without") + " linked clauses"]["ctx"].append((t, any(hit(c, g) for c in ctx)))


def pct(xs):
    return f"{100 * sum(v for _, v in xs) / len(xs):.0f}% ({sum(v for _, v in xs)}/{len(xs)})" if xs else "-"


types = list(dict.fromkeys(r["type"] for r in rows))
print(f"{len(rows)} questions; types: " + ", ".join(f"{t} {sum(r['type'] == t for r in rows)}" for t in types))
for name in ("A raw BM25", "B production search"):
    print(f"\n{name}: recall@1 {pct(res[name]['@1'])}, recall@5 {pct(res[name]['@5'])}")
    for t in types:
        print(f"   {t:14} @1 {pct([x for x in res[name]['@1'] if x[0] == t]):12} @5 {pct([x for x in res[name]['@5'] if x[0] == t])}")
for name in [n for n in res if n.startswith("C")]:
    print(f"\n{name}: deciding clause in the model's context {pct(res[name]['ctx'])}")
misses = [r["id"] for r, (_, ok) in zip(rows, res["B production search"]["@5"]) if not ok]
print("\nproduction search misses at 5:", misses)
