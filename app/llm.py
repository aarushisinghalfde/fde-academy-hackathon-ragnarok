"""LLM access: a fallback chain across OpenAI-compatible providers, with a disk cache keyed by the prompt.

LLM_CHAIN = base_url|model|KEY_ENV_NAME, comma separated, tried in order. The model never computes an amount
or a date (those come from Python); it only reads retrieved clauses and picks the answer and the clause.
"""
import hashlib
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(os.environ.get("CACHE_DIR", os.path.join(HERE, ".cache")), "llm")
os.makedirs(CACHE, exist_ok=True)


def chain():
    return [m.split("|") for m in os.environ.get("LLM_CHAIN", "").split(",") if m.count("|") == 2]


def available():
    return any(os.environ.get(k) or k == "NONE" for _, _, k in chain())


def complete(system, user, max_tokens=700, json_mode=True):
    """Return the model's text, or None when no model answered."""
    key = hashlib.sha256(json.dumps([system, user, max_tokens]).encode()).hexdigest()[:24]
    path = os.path.join(CACHE, key + ".json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))["text"]
    from openai import OpenAI
    for base_url, model, key_env in chain():
        k = os.environ.get(key_env, "")
        if key_env != "NONE" and not k:
            continue
        try:
            client = OpenAI(base_url=base_url, api_key=k or "none", timeout=25, max_retries=0)
            kw = {"response_format": {"type": "json_object"}} if json_mode else {}
            try:
                out = client.chat.completions.create(model=model, temperature=0, max_tokens=max_tokens,
                                                     messages=[{"role": "system", "content": system},
                                                               {"role": "user", "content": user}], **kw)
            except Exception:
                if not kw:
                    raise
                out = client.chat.completions.create(model=model, temperature=0, max_tokens=max_tokens,
                                                     messages=[{"role": "system", "content": system},
                                                               {"role": "user", "content": user}])
            text = out.choices[0].message.content or ""
            if text.strip():
                json.dump({"model": model, "text": text}, open(path, "w", encoding="utf-8"), ensure_ascii=False)
                return text
        except Exception as e:
            print(f"llm {model}: {type(e).__name__}: {str(e)[:120]}")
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
