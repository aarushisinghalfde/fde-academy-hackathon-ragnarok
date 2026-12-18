"""Clause-level chunking and hybrid-ready retrieval.

Each chunk is one clause, section, endorsement, paragraph, bullet or sheet, so a citation can name the
clause that decides the answer: "16_Motor_Claims_Manual_2026.pdf, section 7.3".

Every chunk carries metadata: file, locator, doc_type, authority, status (in_force, proposed, draft,
archived, under_review, unreadable, restricted), insurer, version, restricted_to.

Retrieval = BM25 (with insurance synonyms) -> metadata filter (never archived/draft/other-insurer/proposed
text as a source of rules; restricted chunks only for the allowed role) -> authority-aware rerank.
Embeddings (bge-small) can be added as a second ranked list merged with reciprocal rank fusion; see
DECISIONS.md.
"""
import re

from rank_bm25 import BM25Okapi

SYNONYMS = {
    "rc": "registration certificate", "nil dep": "nil depreciation", "zero dep": "nil depreciation",
    "zd": "nil depreciation", "towing": "towing tow towed", "flatbed": "towing tow flatbed", "hauled": "towing",
    "tow": "towing", "intimate": "intimate intimation report", "report": "intimate intimation", "ncb": "no claim bonus",
    "consumables": "consumables consumable", "photos": "photographs photo assessment", "photographs": "photo assessment",
    "katega": "depreciation", "kitna": "how much", "tyre": "tyres tyre", "aadhaar": "aadhaar", "update": "update updates",
}
STOP = set("a an the of to in on for and or is are be by with what which who how much many does do can could i my me "
           "it its at as from that this there their our your will would should may must after before under".split())

CLAUSE_PATTERNS = [
    # policy wording clauses (A1, C4A, F1 ...) and schedules
    (re.compile(r"^(?:(?P<c>[A-Z]\d{1,2}[A-Z]?)\s|(?P<s>Schedule [A-Z])\b)", re.M), "wording"),
]


def tokenize(text):
    t = text.lower()
    for k, v in SYNONYMS.items():
        if re.search(r"\b" + re.escape(k) + r"\b", t):
            t += " " + v
    return [w for w in re.findall(r"[a-z0-9₹]+", t) if w not in STOP]


def _split(text, pattern, label):
    """Split text at each match of pattern; return [(locator, chunk)]."""
    out, marks = [], [(m.start(), label(m)) for m in pattern.finditer(text)]
    if not marks:
        return []
    if marks[0][0] > 0 and text[:marks[0][0]].strip():
        out.append(("heading", text[:marks[0][0]]))
    for i, (pos, loc) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        out.append((loc, text[pos:end]))
    return out


def chunk_document(file, text, doc_type):
    if doc_type == "wording":
        pat = re.compile(r"^(?:([A-Z]\d{1,2}[A-Z]?) |(Schedule [A-Z])\b)", re.M)
        return _split(text, pat, lambda m: f"clause {m.group(1)}" if m.group(1) else m.group(2))
    if doc_type == "manual":
        pat = re.compile(r"^(?:(\d{1,2}\.\d{1,2})\s|(Annexure [A-E])\b|(\d{1,2})\. [A-Z])", re.M)
        chunks = _split(text, pat, lambda m: f"section {m.group(1)}" if m.group(1) else (m.group(2) or f"section {m.group(3)}"))
        # endorsements inside Annexure C become their own chunks
        extra = []
        for loc, t in chunks:
            if loc == "Annexure C":
                flat = re.sub(r"\s+", " ", t)
                for m in re.finditer(r"E-\s?(\d{2})\s+(.*?)(?=E-\s?\d{2}\s|LaneSure General|$)", flat):
                    extra.append((f"Annexure C, endorsement E-{m.group(1)}", "Endorsement E-" + m.group(1) + " " + m.group(2)))
        return chunks + extra
    if doc_type in ("sop",):
        pat = re.compile(r"^(\d{1,2})\. [A-Z]", re.M)
        return _split(text, pat, lambda m: f"section {m.group(1)}")
    if doc_type in ("circular", "regional_memo", "policy"):
        pat = re.compile(r"^(?:(\d)\.?\s|(R\d+)\s)", re.M)
        parts = _split(text, pat, lambda m: f"paragraph {m.group(1)}" if m.group(1) else f"clause {m.group(2)}")
        return [("whole", text)] + parts
    if doc_type == "bulletin":
        return [("item " + str(i), l) for i, l in enumerate((l for l in text.splitlines() if l.startswith("- ")), 1)] or [("whole", text)]
    if file.endswith(".md") and "##" not in text and "**" in text:  # FAQ: question blocks
        return [(f"Q{i}", b) for i, b in enumerate(text.split("\n\n"), 1) if b.strip()]
    return []


class Index:
    def __init__(self, docs):
        self.chunks = []
        by_file = {}
        for d in docs:
            by_file.setdefault(d["file"], []).append(d)
        for file, pages in by_file.items():
            meta = pages[0]["meta"]
            whole = "\n".join(p["text"] for p in pages)
            parts = chunk_document(file, whole, meta.get("doc_type")) if not meta.get("status") in ("unreadable", "restricted") else []
            if not parts:
                parts = [(p["locator"], p["text"]) for p in pages]
                metas = [p["meta"] for p in pages]
            else:
                metas = [meta] * len(parts)
            for (loc, text), m in zip(parts, metas):
                self.chunks.append({"file": file, "rel": pages[0]["rel"], "locator": loc, "text": text.strip(), "meta": m})
        self.bm25 = BM25Okapi([tokenize(c["file"] + " " + c["text"]) for c in self.chunks])

    def allowed(self, c, role, include_excluded=False):
        m = c["meta"]
        if m.get("restricted_to") and role != m["restricted_to"]:
            return False
        if include_excluded:
            return True
        return m.get("authority", 5) > 0 and m.get("status") not in ("proposed", "draft", "archived", "under_review")

    def search(self, query, role, k=5, include_excluded=False, doc_types=None):
        scores = self.bm25.get_scores(tokenize(query))
        ranked = []
        for i, s in enumerate(scores):
            c = self.chunks[i]
            if s <= 0 or not self.allowed(c, role, include_excluded):
                continue
            if doc_types and c["meta"].get("doc_type") not in doc_types:
                continue
            boost = 1 + 0.03 * c["meta"].get("authority", 5)
            ranked.append((s * boost, c))
        ranked.sort(key=lambda x: -x[0])
        return ranked[:k]

    def find(self, file_part=None, locator=None, text_part=None):
        out = []
        for c in self.chunks:
            if file_part and file_part.lower() not in c["file"].lower():
                continue
            if locator and c["locator"] != locator:
                continue
            if text_part and text_part.lower() not in c["text"].lower():
                continue
            out.append(c)
        return out


def cite(c):
    return f"{c['file']}, {c['locator']}"
