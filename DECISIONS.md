# Decision log (at least three decisions)

Copy this block once per decision.

## Decision: Trace every /ask request with the plain LangSmith SDK, request-scoped and masked
- **Context:** the only view of how an answer was made was the small `trace` dict (route, deterministic, llm_used).
  Debugging a wrong answer meant print statements. We want the full path per request: guard, entities, access,
  which handler answered, SQL, BM25 hits, every model attempt (fallbacks, 429s, cache hits), grounding check.
- **Options:** (1) LangChain callbacks: we have no LangChain, so we would add a framework only for tracing;
  (2) OpenTelemetry + a collector: more setup, and no LLM/retriever views; (3) the `langsmith` SDK alone
  (`@traceable`, `trace`, `wrap_openai`).
- **Chosen because:** (3) is decorators only, with no logic change. Tracing off gives the same 53 answers byte for
  byte (91/110 in that run, all misses from the free-model quota). Tracing on also gives the same answers, with about
  1 ms added per deterministic request.
- **How:** `app/tracing.py` is the single integration point. The SDK's global switch is forced off and tracing is
  turned on only inside the `/ask` handler, so the KB build and the eval scripts never trace (0 traces at startup).
  The client's `hide_inputs`/`hide_outputs` run `guard.mask_for_model` on every span, for every role. A manager's
  reply carries full contact details; their trace does not (raw-PII scan of all uploads: 0 matches). A handler group
  is one `dispatch:<group>` span (tried / matched), not one span per handler, which would mean about 20 empty spans.
- **Trade-off:** a third party now receives masked questions, answers and clause text. Error tracebacks are not
  passed through the mask (they hold file paths, not user data). Nested spans inherit the root's metadata.
- **Revisit when:** we need traces in our own cloud (switch to OTel export), or sampling is needed at volume
  (`LANGSMITH_SAMPLING_RATE`).

## Decision: Full-depth traces: a span per handler and lookup, and the whole LLM prompt
- **Context:** traces showed the route but not the reasoning behind it. A deterministic answer showed its SQL but
  not which handler ran it or which document facts it used. The LLM prompt was cut at 2,000 chars, so about 60% of
  the sources the model saw were missing.
- **Options:** (1) keep `dispatch:<group>` spans only; (2) one span per handler tried, plus spans on the knowledge-base
  and rule lookups, and a raised string limit.
- **Chosen because:** (2) turns any trace into an audit trail: each handler tried (answered / passed), then
  `kb.garage_status`, `kb.schedule_for`, `rules.wording_for`, `kb.docs_for_claim`, `approval_rule`, `photo_limit`
  and so on, plus `rag.context` (every `[S<n>]` source, and why it was included or dropped) and `rag.read_model_answer`.
  Follow-ups show `claim_from_memory` on the root. All 53 answers are byte-identical with these spans added.
- **How:** `tracing.step()` drops the knowledge base, rule set and database from span inputs, and reduces objects
  to a label. `MAX_STR` is 30,000 (`LANGSMITH_MAX_STR`). Masking still applies to every string.
- **Trade-off:** more spans per trace (about 18 for a payable answer, about 40 for a RAG answer) and longer
  third-party payloads (still masked). This replaces the earlier "no span per handler" choice.
- **Revisit when:** trace volume or cost matters: sample, or lower `LANGSMITH_MAX_STR`.

## Decision 1: <one sentence>
- **Context:** what forced the choice.
- **Options:** the two or three you considered.
- **Chosen because:** the reason, with a number from your tests where you have one.
- **Trade-off:** what you gave up.
- **Revisit when:** the signal that would change your mind.
