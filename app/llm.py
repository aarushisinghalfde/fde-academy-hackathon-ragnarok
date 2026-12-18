"""LLM access: a fallback chain across OpenAI-compatible providers, with a disk cache keyed by the prompt.

LLM_CHAIN = base_url|model|KEY_ENV_NAME, comma separated, tried in order. The model never computes an amount
or a date (those come from Python); it only reads retrieved clauses and picks the answer and the clause.
"""
import hashlib
import json
import os
import re
import time

import guard
import tracing

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(os.environ.get("CACHE_DIR", os.path.join(HERE, ".cache")), "llm")
os.makedirs(CACHE, exist_ok=True)
BUDGET_S = float(os.environ.get("LLM_BUDGET_S", "45"))  # the contract allows 60 s per answer
STATS = {"calls": 0, "cache_hits": 0, "blocked_pii": 0, "failed": 0, "last_error": None}


def prepare(system, user):
    """The only way text reaches a model: mask, then verify. Returns (system, user) or None when PII is left."""
    s, u = guard.mask_for_model(system), guard.mask_for_model(user)
    if guard.has_raw_pii(s) or guard.has_raw_pii(u):
        return None
    return s, u


def chain():
    return [m.split("|") for m in os.environ.get("LLM_CHAIN", "").split(",") if m.count("|") == 2]


def status():
    """For /health: is a model configured? Never returns a key, only whether one is present."""
    models = chain()
    return {"models": [m for _, m, _ in models], "key_present": {k: bool(os.environ.get(k)) for _, _, k in models},
            **STATS}


def available():
    return any(os.environ.get(k) or k == "NONE" for _, _, k in chain())


@tracing.traceable(name="llm.chain", run_type="chain",
                   process_inputs=lambda d: {"system": d["system"], "user": d["user"],
                                             "max_tokens": d.get("max_tokens", 3000), "json_mode": d.get("json_mode", True)},
                   process_outputs=lambda o: {"text": o})
def complete(system, user, max_tokens=3000, json_mode=True):
    """Return the model's text, or None when no model answered (or the prompt failed the PII check)."""
    prepared = prepare(system, user)
    if prepared is None:
        STATS["blocked_pii"] += 1
        tracing.annotate(metadata={"blocked_pii": True}, tags=["blocked_pii"])
        print("llm: prompt still held personal data after masking; not sent")
        return None
    system, user = prepared
    key = hashlib.sha256(json.dumps([system, user, max_tokens]).encode()).hexdigest()[:24]
    path = os.path.join(CACHE, key + ".json")
    if os.path.exists(path):
        STATS["cache_hits"] += 1
        cached = json.load(open(path, encoding="utf-8"))
        tracing.annotate(metadata={"cache_hit": True, "model_used": cached.get("model")}, tags=["cache_hit"])
        return cached["text"]
    tracing.annotate(metadata={"cache_hit": False})
    attempts = []
    from openai import OpenAI
    t0 = time.time()
    for base_url, model, key_env in chain():
        k = os.environ.get(key_env, "")
        if key_env != "NONE" and not k:
            continue
        left = BUDGET_S - (time.time() - t0)
        if left < 5:
            break
        for attempt in (1, 2):
            try:
                STATS["calls"] += 1
                attempts.append(model)
                client = tracing.wrap_openai(OpenAI(base_url=base_url, api_key=k or "none", timeout=min(25, left), max_retries=0))
                kw = {"response_format": {"type": "json_object"}} if json_mode else {}
                if "openrouter" in base_url:
                    kw["extra_body"] = {"reasoning": {"effort": "low"}}  # reasoning tokens must not eat the answer
                msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
                try:
                    out = client.chat.completions.create(model=model, temperature=0, max_tokens=max_tokens, messages=msgs, **kw)
                except Exception as e:
                    if "429" in str(e) or not kw.get("response_format"):
                        raise
                    kw.pop("response_format")
                    out = client.chat.completions.create(model=model, temperature=0, max_tokens=max_tokens, messages=msgs, **kw)
                text = out.choices[0].message.content or ""
                if text.strip() and (not json_mode or parse_json(text) is not None):
                    json.dump({"model": model, "text": text}, open(path, "w", encoding="utf-8"), ensure_ascii=False)
                    tracing.annotate(metadata={"model_used": model, "attempts": attempts})
                    return text
                STATS["failed"] += 1
                print(f"llm {model}: empty or incomplete reply ({len(text)} chars)")
                if attempt == 1 and BUDGET_S - (time.time() - t0) > 15:
                    continue  # free providers sometimes return an empty body; one retry of the same model
                break
            except Exception as e:
                STATS["failed"] += 1
                STATS["last_error"] = f"{model}: {type(e).__name__}: {str(e)[:160]}"
                print(f"llm {STATS['last_error']}")
                if "429" in str(e) and attempt == 1 and BUDGET_S - (time.time() - t0) > 10:
                    time.sleep(2)
                    continue
                break
    tracing.annotate(metadata={"model_used": None, "attempts": attempts}, tags=["no_model_answered"])
    return None


def parse_json(text):
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None
