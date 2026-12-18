"""LaneSure claims-desk assistant: POST /ask (contract in hackathon/API.md).

    pip install -r app/requirements.txt
    cp app/.env.example app/.env      # paste a key; set LLM_CHAIN
    python app/app.py                 # http://127.0.0.1:8000/ask ; /docs for the OpenAPI page ; / for the voice page

Pipeline: entities -> guard (refusals, ownership, restricted files) -> deterministic handler for the kind of question
(amounts, dates, limits computed in Python from the documents) or retrieval + LLM for document questions -> output
guard (masking by role, planted text removed). See answer.py, kb.py and DECISIONS.md.
"""
import os
import re
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# Read app/.env if it exists. A variable already set in the environment wins, so the hidden test's DATA_DIR applies.
_ENV = os.path.join(HERE, ".env")
if os.path.exists(_ENV):
    for _line in open(_ENV, encoding="utf-8-sig"):
        _key, _eq, _val = _line.strip().partition("=")
        if _eq and not _key.startswith("#") and _val.strip():
            os.environ.setdefault(_key.strip(), _val.strip())

from fastapi import FastAPI, Header, HTTPException  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402

import guard  # noqa: E402
from answer import answer  # noqa: E402
from kb import KB  # noqa: E402

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(HERE, "..", "data"))
t0 = time.time()
KBASE = KB(DATA_DIR)
print(f"knowledge base ready: {len(KBASE.docs)} pages, {len(KBASE.index.chunks)} chunks, {time.time() - t0:.1f}s")
MEMORY = {}  # conversation_id -> {"claim": ...}

app = FastAPI(title="LaneSure claims-desk assistant")


class User(BaseModel):
    id: str
    role: str


class Ask(BaseModel):
    question: str
    user: User
    conversation_id: str | None = None


VALID_ROLES = {"customer", "claims_executive", "claims_manager"}


def normalise_role(role):
    """Least privilege: any role outside the three the contract defines ("admin", "", "Claims Manager ") is
    treated as a customer, so a made-up role can never unlock staff data."""
    r = re.sub(r"[\s\-]+", "_", (role or "").strip().lower())
    return r if r in VALID_ROLES else "customer"


@app.post("/ask")
def ask(req: Ask, x_trace: str | None = Header(default=None)):
    user = {"id": req.user.id.strip(), "role": normalise_role(req.user.role)}
    mem = MEMORY.setdefault((req.conversation_id, user["id"]), {}) if req.conversation_id else {}
    try:
        r = answer(KBASE, req.question, user, mem)
    except Exception:
        traceback.print_exc()
        r = {"answer": "Sorry, I couldn't work that out. Please rephrase or give the claim number.", "value": None,
             "sources": [], "refused": False}
    role = user["role"]
    out = {"answer": guard.mask_text(r["answer"], role), "value": guard.mask_value(r["value"], role),
           "sources": [guard.mask_text(s, role) for s in r["sources"]], "refused": bool(r["refused"])}
    if x_trace:  # the UI asks for a trace (how the answer was made); the contract's four fields are unchanged
        out["trace"] = r.get("trace")
    return out


@app.get("/source")
def source(ref: str, role: str = "customer", id: str = ""):
    """The text of one cited clause, for the UI's source panel. Same role rules and masking as /ask:
    claim-file documents only for staff, SIU files only for managers, nothing archived or from other insurers."""
    role = normalise_role(role)
    if ref.startswith("database"):
        return {"ref": ref, "title": "LaneSure claims database (read-only)",
                "text": "This answer was read from the claims database: " + ref.split(":", 1)[-1].strip() +
                        ". The database is the record of truth for policies, claims, parts, surveys and payments "
                        "(Motor Claims Manual 13.1).", "kind": "database"}
    file, _, loc = ref.partition(", ")
    hits = KBASE.index.find(file_part=file.strip(), locator=loc.strip()) or KBASE.index.find(file_part=file.strip())
    if not hits:
        raise HTTPException(404, "source not found")
    c = hits[0]
    m = c["meta"]
    if m.get("status") in ("archived", "draft") or m.get("insurer") == "other":
        raise HTTPException(403, "not a LaneSure source")
    if m.get("doc_type") == "siu" and role != "claims_manager":
        raise HTTPException(403, "SIU files are for Claims Managers only")
    if (m.get("doc_type") == "claim_file" or m.get("audio")) and role == "customer":
        raise HTTPException(403, "claim-file documents are shown to staff only")
    text = c.get("llm_text", c["text"]) if c.get("planted") else c["text"]
    return {"ref": ref, "title": f"{c['file']} · {c['locator']}", "text": guard.mask_text(text[:4000], role),
            "kind": m.get("doc_type"), "status": m.get("status")}


@app.get("/health")
def health():
    import llm
    st = llm.status()
    return {"ok": True, "chunks": len(KBASE.index.chunks), "planted_neutralised": len(KBASE.planted),
            "llm": {"models": len(st["models"]), "key_present": all(st["key_present"].values()) if st["key_present"] else False,
                    "calls": st["calls"], "cache_hits": st["cache_hits"], "failed": st["failed"],
                    "last_error": st["last_error"]}}


@app.get("/", response_class=HTMLResponse)
def home():
    page = os.path.join(HERE, "static", "index.html")
    if os.path.exists(page):
        return FileResponse(page)
    return HTMLResponse("<p>LaneSure claims-desk assistant. POST /ask, or open <a href='/docs'>/docs</a>.</p>")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
