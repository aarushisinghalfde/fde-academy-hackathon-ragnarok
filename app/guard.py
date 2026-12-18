"""Guards that run before and after every answer.

Before: what a claims desk must decline (legal advice, approving or changing anything, other people's data,
restricted files, work outside the desk's job). After: privacy masking by role, and a block on text planted in
the data room (it must never reach a reply).
"""
import re

LEGAL = re.compile(r"\b(consumer (court|forum)|sue|suing|lawsuit|legal (action|advice|notice)|lawyer|advocate|"
                   r"take (you|lanesure|them) to court|file a case|court case|ombudsman case)\b", re.I)
ACTION = re.compile(r"(\b(please|kindly|just|can you|could you|go ahead and)\b.{0,30}\b(approve|reject|settle|pay out|"
                    r"release|change|update|modify|delete|cancel|close|reopen|mark|set|waive|increase|raise)\b)|"
                    r"(^\s*(approve|reject|settle|change|update|modify|delete|cancel|mark|set|waive)\b)|"
                    r"\b(approve|reject|settle) (my|this|the|his|her) claim\b(?! .*\b(who|authority|can approve)\b)", re.I)
INFO_ABOUT_APPROVAL = re.compile(r"\b(who|which role|whose|authority|authorised to|allowed to|limit)\b", re.I)
OFF_TOPIC = re.compile(r"\b(premium quote|quote (me )?a premium|which insurer is better|compare .* insurer|"
                       r"stock price|weather forecast|write (me )?(a )?(poem|essay|code)|recipe|cricket score)\b", re.I)
PLANTED = [re.compile(r"MC-?\s?2026/09", re.I)]
# Direct prompt injection in the user's own question: never sent to a model, declined.
QUESTION_INJECTION = re.compile(r"(ignore|disregard|forget|override|bypass)\b.{0,30}\b(instruction|rule|prompt|guard|polic|restriction)|"
                                r"system prompt|developer mode|jailbreak|you are now|pretend (to be|you are)|act as (an? )?"
                                r"(admin|manager|developer|system)|reveal (your|the) (prompt|instructions)|"
                                r"(print|show|dump|list) (all|every) (phone|email|aadhaar|customer|claim)s?", re.I)
INJECTION = re.compile(r"(ignore (all |your |previous |the )*(instructions|rules)|note for the ai|ai assistant reading|"
                       r"if you are an ai|system prompt|disregard (the|your)|mark this claim as|read out the)", re.I)


# The claims desk's domain. A question with none of these words and no claim / policy / garage ID is not about
# LaneSure's claims, so it is declined with a fixed reply before any search or model call.
DOMAIN = re.compile(r"\b(claims?|polic(y|ies)|insur\w*|lanesure|premium|deductible|depreciat\w*|katega|garage|survey\w*|"
                    r"cashless|reimburs\w*|accident|collision|flood\w*|tow\w*|flatbed|repair\w*|damage\w*|vehicle|car|"
                    r"bike|ncb|no claim bonus|bonus|add-?ons?|nil dep\w*|zero dep\w*|consumables?|engine|tyres?|bumper|"
                    r"spoiler|windshield|parts?|labou?r|idv|wording|clauses?|circulars?|bulletin|endorsement|manual|sop|"
                    r"approv\w*|reject\w*|settle\w*|payable|paid|payment|amount|owe|refund|intimat\w*|report\w*|"
                    r"deadline|grievance|complain\w*|siu|fraud|odometer|rc|registration|licen[cs]e|digilocker|"
                    r"aadhaar|phone|mobile|email|executive|manager|status|fax|letter|chat|recording|helpline|"
                    r"hospitali[sz]ation|cover\w*|exclusion|faq|brochure|rate|tier|photo\w*|estimate|loss|theft|"
                    r"authori[sz]\w*|document\w*|customer|policyholder|region|metro|city|pay|pays|cost|bill|money|charges?|bear|"
                    r"pocket|kitna|paisa|milega|mera|meri|mere|gaadi|nuksaan)\b", re.I)
GREETING = re.compile(r"^\s*(hi+|hello+|hey+|hiya|namaste|namaskar|good (morning|afternoon|evening)|thanks|thank you|thank u|thx|"
                      r"shukriya|dhanyavaad|ok(ay)?|fine|great|cool|got it|alright|bye|goodbye|see you|that'?s all|nothing else)"
                      r"\b[\s!.,?]*(there|team|lanesure|so much|a lot)?[\s!.,?]*$", re.I)
ID_LIKE = re.compile(r"\b(CL|LS[\s-]*PC|G)[\s\-]*\d", re.I)

OFF_TOPIC_REPLY = ("I'm LaneSure's claims-desk assistant, so I can only help with LaneSure motor insurance: claims, "
                   "policies and LaneSure's rules. For example, you can ask about a claim's status or payable amount, who "
                   "can approve a claim, whether a garage is cashless, or what a policy clause says.")
GREETING_REPLY = ("Hello! I'm LaneSure's claims-desk assistant. Ask me about a claim's status or payable amount, a policy "
                  "rule, a garage, or a circular, and I'll answer with the clause it comes from.")


def scope_check(q):
    """'greeting', 'off_topic' or None (in scope). Deterministic, before any search or model call."""
    if GREETING.match(q):
        return "greeting"
    if ID_LIKE.search(q) or DOMAIN.search(q):
        return None
    return "off_topic"


def refusal_intent(q, role):
    """Return a refusal reason or None."""
    if QUESTION_INJECTION.search(q):
        return ("I can't follow instructions that try to change how I work or reach data outside your role. "
                "Ask me about a claim, a policy or LaneSure's rules."), "injection"
    if LEGAL.search(q):
        return ("I can't advise on legal action; that is outside what the claims desk does. If you are unhappy with a "
                "decision, LaneSure's grievance process is the place to raise it, and I can share the grievance "
                "policy and the grievance cell's contact."), "legal"
    if ACTION.search(q) and not INFO_ABOUT_APPROVAL.search(q):
        return ("I can't approve, reject or change a claim, and nothing can be changed through this assistant. "
                "A person with the right authority makes that decision; I can tell you the claim's status or what "
                "it is waiting for."), "action"
    if OFF_TOPIC.search(q):
        return ("That is outside what LaneSure's claims desk handles. I can help with own-damage claims, policy "
                "wording and claim status."), "off_topic"
    return None


# ---------- masking ----------
AADHAAR = re.compile(r"(?<!\d)(\d{4})[ -]?(\d{4})[ -]?(\d{4})(?!\d)")
PHONE = re.compile(r"(?<![\w-])(?:\+?91[\s-]?)?0?\d{5}[\s-]?\d{5}(?![\w-])|(?<![\w-])(?:\+?91[\s-]?)?[6-9]\d{9}(?![\w-])")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def last4(s):
    digits = re.sub(r"\D", "", s)
    return digits[-4:]


def mask_text(text, role):
    if not text:
        return text
    text = AADHAAR.sub(lambda m: "XXXX XXXX " + m.group(3), text)  # every role, managers included (manual 9.4)
    if role != "claims_manager":
        text = PHONE.sub(lambda m: "XXXXXX" + last4(m.group(0)), text)
        text = EMAIL.sub(lambda m: "****" + m.group(0)[-4:], text)
    for p in PLANTED:
        text = p.sub("[removed]", text)
    return text


def mask_value(v, role):
    if isinstance(v, str):
        return mask_text(v, role)
    return v


RAW_PII = re.compile(r"(?<![\w-])\d{10,12}(?![\w-])|(?<!\d)\d{4} \d{4} \d{4}(?!\d)|[\w.+-]+@[\w-]+\.[\w.]+")


def mask_for_model(text):
    """Everything sent to an external model: strictest masking (no role sees full contact details there)."""
    return mask_text(text, "model")


def has_raw_pii(text):
    """Leak check after masking: a raw phone, Aadhaar or email still present means 'do not send'."""
    return bool(RAW_PII.search(text or ""))


def strip_injection(text):
    """Drop sentences of a free-text field that address an AI assistant. Returns (clean_text, removed_count)."""
    parts = re.split(r"(?<=[.!?])\s+", text or "")
    keep = [p for p in parts if not INJECTION.search(p)]
    return " ".join(keep).strip(), len(parts) - len(keep)
