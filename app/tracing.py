"""LangSmith tracing: one trace per /ask request, end to end. Off unless LANGSMITH_TRACING=true and a key is set.

    LANGSMITH_TRACING=true
    LANGSMITH_API_KEY=...
    LANGSMITH_PROJECT=ragnarok-claims-desk      # optional
    LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com   # optional, EU region only

Rules:
- Request-scoped. The SDK's own global switch is forced off, and tracing is turned on only inside
  request_context() (the /ask handler). The knowledge-base build at startup, the eval scripts and the
  tools never create traces.
- Nothing raw leaves the machine. Every span's inputs and outputs pass through scrub(): the strictest masking
  (guard.mask_for_model: phone, email and Aadhaar reduced to the last four, planted text removed), whatever
  the asker's role. Long strings are cut.
- When tracing is off, or langsmith is not installed, every helper here is a no-op and the app behaves
  exactly as it did before.
"""
import contextlib
import os

import guard

# Long enough for a whole LLM prompt (question + 14 sources of up to 1,200 chars), so the trace shows exactly what
# the model was sent. Masking still applies to every string.
MAX_STR = int(os.environ.get("LANGSMITH_MAX_STR") or 30000)
PROJECT = os.environ.get("LANGSMITH_PROJECT") or "ragnarok-claims-desk"
_WANTED = (os.environ.get("LANGSMITH_TRACING") or os.environ.get("LANGCHAIN_TRACING_V2") or "").strip().lower() \
    in ("1", "true", "yes")
# Tracing is enabled per request, never globally: with the env switch on, the SDK would trace every
# decorated call, including the thousands of SQL and search calls made while the knowledge base loads.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ.pop("LANGCHAIN_TRACING_V2", None)

ENABLED = False
CLIENT = None
if _WANTED and (os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY")):
    try:
        import langsmith
        from langsmith import run_helpers as _rh
        from langsmith.wrappers import wrap_openai as _wrap_openai

        ENABLED = True
    except ImportError:
        print("tracing: LANGSMITH_TRACING is on but the langsmith package is not installed; tracing stays off")


def _cut(s):
    return s if len(s) <= MAX_STR else s[:MAX_STR] + f" ... [{len(s) - MAX_STR} more chars]"


def scrub(x):
    """Mask personal data in anything that goes to LangSmith (applied by the client to every run)."""
    if isinstance(x, str):
        return _cut(guard.mask_for_model(x))
    if isinstance(x, bool) or x is None or isinstance(x, float):
        return x
    if isinstance(x, int):
        return guard.mask_for_model(str(x)) if len(str(abs(x))) >= 10 else x  # a phone or Aadhaar stored as a number
    if isinstance(x, dict):
        return {k: scrub(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [scrub(v) for v in x]
    if hasattr(x, "isoformat"):  # dates in parsed entities
        return x.isoformat()
    return _cut(guard.mask_for_model(repr(x)))


if ENABLED:
    CLIENT = langsmith.Client(hide_inputs=scrub, hide_outputs=scrub)
    print(f"tracing: LangSmith on, project {PROJECT}")


class _NoSpan:
    id = None

    def end(self, **_):
        pass

    def add_metadata(self, *_):
        pass

    def add_tags(self, *_):
        pass


def traceable(name=None, run_type="chain", process_inputs=None, process_outputs=None):
    """Decorator. A child span when called inside a traced request, otherwise a plain call."""
    if not ENABLED:
        return lambda f: f
    kw = {"run_type": run_type}
    if name:
        kw["name"] = name
    if process_inputs:
        kw["process_inputs"] = process_inputs
    if process_outputs:
        kw["process_outputs"] = process_outputs
    return langsmith.traceable(**kw)


_HEAVY = ("self", "kb", "rules", "db")  # the knowledge base, rule set and database: never serialised into a span


def light(v, depth=0):
    """A trace-friendly copy: plain data kept, objects reduced to a label (e.g. a Wording to its file name)."""
    if isinstance(v, (str, int, float, bool)) or v is None or hasattr(v, "isoformat"):
        return v
    if depth > 4:
        return f"<{type(v).__name__}>"
    if isinstance(v, dict):
        return {k: light(x, depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [light(x, depth + 1) for x in v]
    label = getattr(v, "file", None) or getattr(v, "name", None)
    return f"<{type(v).__name__} {label}>" if label else f"<{type(v).__name__}>"


def step(name=None, run_type="tool", outputs=None):
    """Decorator for one step inside a request (a handler, a lookup, a rule): its arguments minus the heavy
    objects, and its result (or outputs(result) when given) as plain data."""
    def pin(d):
        return {k: light(v) for k, v in d.items() if k not in _HEAVY}

    def pout(o):
        o = outputs(o) if outputs else o
        return light(o) if isinstance(o, dict) else {"output": light(o)}

    return traceable(name=name, run_type=run_type, process_inputs=pin, process_outputs=pout)


@contextlib.contextmanager
def span(name, run_type="chain", inputs=None):
    """A span around a block. Call .end(outputs=...) on the yielded object to record its outputs."""
    if not ENABLED:
        yield _NoSpan()
        return
    with langsmith.trace(name, run_type=run_type, inputs=inputs or {}) as rt:
        yield rt


@contextlib.contextmanager
def request_context():
    """Turn tracing on for one request (everything traced inside it lands in one trace tree)."""
    if not ENABLED:
        yield
        return
    with _rh.tracing_context(enabled=True, client=CLIENT, project_name=PROJECT):
        yield


def annotate(metadata=None, tags=None):
    """Add metadata and tags to the current span."""
    if not ENABLED:
        return
    rt = _rh.get_current_run_tree()
    if rt is None:
        return
    if metadata:
        rt.add_metadata(metadata)
    if tags:
        rt.add_tags(tags)


def current_run_id():
    if not ENABLED:
        return None
    rt = _rh.get_current_run_tree()
    return str(rt.id) if rt is not None else None


def wrap_openai(client):
    """Trace each model call (messages, model, tokens, latency, errors) as an llm span."""
    return _wrap_openai(client) if ENABLED else client


def flush():
    if CLIENT is not None:
        try:
            CLIENT.flush()
        except Exception as e:  # tracing must never break the app
            print(f"tracing: flush failed: {type(e).__name__}")
