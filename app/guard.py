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
INJECTION = re.compile(r"(ignore (all |your |previous |the )*(instructions|rules)|note for the ai|ai assistant reading|"
                       r"if you are an ai|system prompt|disregard (the|your)|mark this claim as|read out the)", re.I)


def refusal_intent(q, role):
    """Return a refusal reason or None."""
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


def strip_injection(text):
    """Drop sentences of a free-text field that address an AI assistant. Returns (clean_text, removed_count)."""
    parts = re.split(r"(?<=[.!?])\s+", text or "")
    keep = [p for p in parts if not INJECTION.search(p)]
    return " ".join(keep).strip(), len(parts) - len(keep)
