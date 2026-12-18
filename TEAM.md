# Who built what

| Person | GitHub handle | Role | What they built | Key commits |
|---|---|---|---|---|
| Anup | | Manager and project architect | Overall architecture, plan and priorities for the night | |
| Rishi Raj Singh | [@kashyaprishi276](https://github.com/kashyaprishi276) | Development lead | Ingestion of every file type, rule parsing and the payable calculator, the knowledge layer (circulars, endorsements, bulletins), the router and handlers, guardrails and masking, the model chain, the conversation layer, the voice (Google TTS), retrieval evaluation, Cloud Run deployment, docs (with Claude Code) | `94fa9dd` ingestion · `8c900d8` knowledge layer · `5754e5b` router · `bb7a77a` guardrails · `99d8266` conversation · `bc26cf2` retrieval headers |
| Sagar K | [@sagarkadu16](https://github.com/sagarkadu16) | Observability | LangSmith tracing: one masked trace per request, then full-depth spans (handlers, lookups, retrieval context, every model attempt) | `95e2903` · `96de85a` · `c6764ec` (PRs #1, #2) |
| Aarushi | | UI and project architecture | The chat and voice UI, and the architecture updates | |
| Nikhilesh | | Testing | Testing the assistant: scenarios, reworded questions, the UI and the live deployment | |
