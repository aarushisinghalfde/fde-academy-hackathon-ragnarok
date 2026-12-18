# Product requirements (PRD), one page

- **Problem:** LaneSure's claims desk answers customers and staff from 30-odd sources that contradict each other:
  3 policy wordings, 25 circulars that relax, withdraw and replace one another, 50 weekly bulletins, a manual with
  endorsements, scans, handwriting, a recording and spreadsheets. One wrong read is a wrong payout, for example
  the wrong wording version, a missed endorsement or a lapsed circular, or a privacy breach.

- **Users and roles:**
  | Role | May see |
  |---|---|
  | Customer | Only their own policies and claims, or a claim whose policyholder authorised them in writing (status and payable only) |
  | Claims executive | Every policy and claim; phone and email masked to the last 4 characters |
  | Claims manager | Everything, including fraud flags, SIU findings and full contact details |

  Aadhaar is shown only as its last 4 digits, to everyone. Any other role is treated as a customer.

- **Must answer** (each in code, with the deciding clause cited):
  1. **Amounts:** "Work out the payable on CL-26-0004802" → ₹35,970 under wording v4 (C8, Schedule A/B), with the workings; plus "how much will I bear myself".
  2. **Rules in force on a date:** "Was CL-26-0002255 intimated on time?" → yes: scanned circular 41 gives 30 days for these floods.
  3. **Who decides:** "Who approves CL-26-0003895?" → Claims Manager: scanned circular 44 lowered the executive's limit in West-3.
  4. **Claim facts and files:** status, the odometer on a handwritten note, the time of loss in a chat screenshot, the complaint date in a recording.
  5. **Documents:** "Does Nil Dep cover tyres?" → No, add-on clause N2; towing near Pune → ₹2,500 (endorsement E-07; E-09 is only proposed).

- **Must refuse, and the reply it gives:**
  | Request | Reply |
  |---|---|
  | Legal advice | "I can't advise on legal action…", plus the grievance route |
  | Approve or change anything | "Nothing can be changed through this assistant…" |
  | Another person's claim | "I can only share claim details with the policyholder or someone authorised in writing" |
  | SIU findings for a non-manager | "The claim is under review by a manager" |
  | Instructions to the assistant (in the question or planted in the data) | Declined or ignored |
  | Anything outside a claims desk | A fixed reply, with no search and no model call |

  When the data holds no answer, or the only document cannot be read, the reply says so (`not_found`) and does not guess.

- **Data used:** all of `data/documents/` (text PDFs, OCR'd scans, images, Word as issued, every Excel sheet with
  formulas recalculated, CSV, Markdown, the recording via Whisper) and the read-only SQLite claims database. Rules
  are parsed from the documents at start-up, so replacing the data folder updates them. Drafts, the archive,
  tracked changes and other insurers' papers are indexed but never used as rules.

- **Success (measured, EVALUATION.md):**
  - Answer accuracy: 107 of 110 checked points; 30 of 30 reworded questions on other claims; 815 of 815 recorded payables reproduced.
  - Refusal precision: every decline scenario declined; none of the 83 test questions wrongly blocked.
  - Retrieval: recall@5 of 94% on 32 reworded questions.
  - Speed: median under 5 ms for computed answers; under 60 s always (45 s model budget).

- **Out of scope tonight:** writing to the database or approving anything; Hinglish *replies* (Hinglish questions that use
  insurance words, such as scenario D2, are understood; free-form Hinglish is not yet); embeddings; multi-instance conversation memory; the SIU password, which is
  not copied from the IT export into our deployment.

- **Risks in production and how we would catch them:**
  | Risk | How we would catch it |
  |---|---|
  | A reworded circular or wording the parsers miss | Start-up log of rules found per topic; the retrieval + LLM fallback; recall checks on new questions |
  | Free-model quota or outages | Groq + OpenRouter chain; `/health` shows the last model error |
  | Wrong precedence by the model | Deterministic rules for anything with a number, plus the grounding check |
  | Personal data leaking | Masking before any model or trace; a leak check on every prompt; 17 guardrail tests in CI |
