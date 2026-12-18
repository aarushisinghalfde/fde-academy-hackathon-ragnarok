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

## Decision: Role-based sign-in for the web page, without changing the /ask contract
- **Context:** the page let anyone pick any role and ID from a list, so a customer could read as a Claims Manager.
  We wanted a sign-in step per role, but the judges' runner calls `/ask` with the user in the body and no login.
- **Options:** (1) make `/ask` require a token: breaks the contract and the scorer; (2) an identity provider
  (OAuth/SSO): far too heavy for a demo; (3) a local accounts file with hashed passwords plus a signed token that
  only the page sends.
- **Chosen because:** (3) gives the page real per-role sign-in and keeps the contract. Score unchanged (107/110).
- **How:** `app/users.json` holds username, role, LaneSure ID and a salted PBKDF2-SHA256 hash (200k rounds); no plain
  passwords. `POST /login` checks username + password + the role picked on the page and returns an HMAC-signed token
  (12 h, key `AUTH_SECRET` in `app/.env`). When `/ask` or `/source` gets a valid token, the token's role and ID win
  over the body, so a signed-in customer cannot ask as a manager. No token: unchanged behaviour. A bad or expired
  token: 401, and the page returns to sign-in. Accounts: `python tools/add_user.py add|remove|list|seed-demo`;
  `seed-demo` writes plain demo passwords to the git-ignored `app/demo_logins.txt`.
- **Trade-off:** `/ask` itself stays open (the contract requires it), so this guards the page, not the API. No
  lockout, password reset or user admin screen; a server restart without `AUTH_SECRET` signs everyone out.
- **Revisit when:** the assistant is exposed beyond the demo: then put `/ask` behind the token too, or a real IdP.

## Decision 1: <one sentence>
- **Context:** what forced the choice.
- **Options:** the two or three you considered.
- **Chosen because:** the reason, with a number from your tests where you have one.
- **Trade-off:** what you gave up.
- **Revisit when:** the signal that would change your mind.
