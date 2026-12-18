"""Run all scenario questions in-process (no server needed) and score them. Usage: python tools/local_run.py [-v]"""
import json, sys, os, time
sys.path.insert(0, "app"); sys.path.insert(0, "tools")
for _l in open("app/.env") if os.path.exists("app/.env") else []:
    _k, _e, _v = _l.strip().partition("=")
    if _e and not _k.startswith("#") and _v:
        os.environ.setdefault(_k, _v)
import app as A
from fastapi.testclient import TestClient
cl = TestClient(A.app)
def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
QFILE, KFILE = _arg("--questions", "scenarios/questions.jsonl"), _arg("--key", "scenarios/key.jsonl")
rows = [json.loads(l) for l in open(QFILE)]
out = []
for r in rows:
    t = time.time()
    resp = cl.post("/ask", json={"question": r["question"], "user": r["user"], "conversation_id": r["conversation_id"]}).json()
    out.append({"id": r["id"], "latency_ms": int((time.time() - t) * 1000), "response": resp})
with open("answers.jsonl" if QFILE.startswith("scenarios") else "/tmp/answers_own.jsonl", "w") as f:
    for o in out: f.write(json.dumps(o, ensure_ascii=False) + "\n")
import score
key = [json.loads(l) for l in open(KFILE)]
summary, srows = score.score(key, out)
print(json.dumps(summary))
import llm; print("LLM stats:", llm.STATS)
kmap = {k["id"]: k for k in key}
for o in out:
    ok, why = score.check(kmap[o["id"]]["expect"], o["response"])
    if not ok or "-v" in sys.argv:
        rr = o["response"]
        print(f"--- {o['id']} {why} | value={rr['value']!r} refused={rr['refused']} | {rr['sources'][:4]}\n    {rr['answer'][:260]}")
