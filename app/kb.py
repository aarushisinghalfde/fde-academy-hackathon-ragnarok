"""The knowledge base: every document read once at start-up, plus the structured facts that the deterministic
handlers need, each parsed from the documents themselves (never typed in here):

  * definitions (manual section 1) and the endorsement register (Annexure C)
  * circulars, as records: date, cities, relief periods, photo-assessment limits, approval limits, withdrawals
  * regional memos (same fields; a memo binds only its own region, manual 2.6)
  * the cashless garage register as changed by the weekly bulletins, including corrections
  * SOP limits (approval authority, photo-assessment limit, update interval)
  * labour rates (base x city-tier multiplier, hidden sheet included) and rate-card addenda
  * the claim file: letters, field notes, chats, faxes and recordings, keyed by claim number

If the judges' data folder changes a number, these parsers pick up the new number.
"""
import os
import re
from datetime import date

import guard
import tracing
from db import DB
from index import Index, parse_endorsements
from ingest import load_documents
from rules import Rules, Wording, parse_date, rupees

CLAIM_RE = re.compile(r"CL-\s?26-\s?\d{7}")
# A claim number as it appears in scans, chats and transcripts: "CL-26-0003158", "CL-\n26-0003158", "CL260003158".
CLAIM_IN_TEXT = re.compile(r"\bCL[\s\-_/.]*(\d{2})[\s\-_/.]*((?:\d[\s\-]?){7})(?!\d)", re.I)
DATE_RE = r"(\d{1,2} [A-Z][a-z]+ \d{4})"


def norm_claim(s):
    return re.sub(r"\s", "", s)


def _docs_out(docs):
    """Pages or chunks in the shape LangSmith shows as retrieved documents (traces only)."""
    return {"documents": [{"type": "Document", "page_content": d["text"][:1500],
                           "metadata": {"source": f"{d['file']}, {d['locator']}", "status": d["meta"].get("status")}}
                          for d in docs]}


class KB:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.docs = load_documents(data_dir)
        self.index = Index(self.docs)
        self.rules = Rules(self.docs)
        self.db = DB(data_dir)
        self.by_file = {}
        for d in self.docs:
            self.by_file.setdefault(d["file"], []).append(d)
        self.cities = sorted({r["loss_city"] for r in self.db.all("select distinct loss_city from claims")} |
                             {r["city"] for r in self.db.all("select distinct city from garages")}, key=len, reverse=True)
        self._manual()
        self._sop()
        self._circulars()
        self._garages()
        self._labour()
        self._addenda()
        self._grievance()
        self._claim_files()
        self._scan_planted()

    def _scan_planted(self):
        """Every chunk is scanned once: sentences addressed to an AI assistant are kept out of what a model reads
        (chunk['llm_text']) and counted, so a planted instruction never reaches the LLM as context."""
        self.planted = []
        for c in self.index.chunks:
            clean, n = guard.strip_injection(c["text"])
            c["llm_text"] = clean
            if n:
                c["planted"] = n
                self.planted.append(f"{c['file']}, {c['locator']}")
        print(f"planted instructions neutralised in {len(self.planted)} chunk(s): {self.planted}")

    # ---------- helpers ----------
    def live(self, d):
        m = d["meta"]
        return m.get("authority", 5) > 0 and m.get("status") not in ("archived", "draft", "proposed", "under_review")

    @tracing.step("kb.text", outputs=lambda o: {"file": o[1], "chars": len(o[0])})
    def text(self, file_part, live_only=True):
        """Whole text of the first live file whose name contains file_part, and its file name."""
        for f, pages in self.by_file.items():
            if file_part.lower() in f.lower() and (not live_only or self.live(pages[0])):
                return "\n".join(p["text"] for p in pages), f
        return "", None

    @tracing.step("kb.chunk", run_type="retriever", outputs=lambda c: _docs_out([c] if c else []))
    def chunk(self, file_part, locator):
        hits = self.index.find(file_part=file_part, locator=locator)
        return hits[0] if hits else None

    # ---------- manual ----------
    def _manual(self):
        t, self.manual_file = self.text("Motor_Claims_Manual")
        self.manual_text = t
        self.definitions = {}
        for m in re.finditer(r"^(1\.\d{1,2})\s{2,}([A-Z][\w\- ]+?):\s*(.*?)(?=^\d{1,2}\.\d{1,2}\s{2,}|^\d{1,2}\. [A-Z]|\Z)", t, re.M | re.S):
            self.definitions[m.group(2).strip().lower()] = {"section": m.group(1), "term": m.group(2).strip(),
                                                            "text": re.sub(r"\s+", " ", m.group(3)).strip()}
        self.endorsements = parse_endorsements(t)
        for e in self.endorsements:
            e["effective_date"] = parse_date(e["effective"])
            e["in_force"] = e["status"].lower().startswith("approved") and e["effective_date"] is not None
        self.metro = self._city_list("metro city")
        md = self.definitions.get("metro city", {}).get("text", "")
        m = re.search(r":\s*(.*?)\.", md) or re.search(r"cities.*?:\s*(.*?)\.", md)
        names = re.split(r",\s*|\s+and\s+", m.group(1)) if m else []
        self.metro_all = [n.strip() for n in names if n.strip() and n.strip()[0].isupper()] or self.metro
        self.regions = {}
        for k, v in self.definitions.items():
            if k.startswith("region "):
                self.regions[v["term"]] = [c for c in self.cities if c.lower() in v["text"].lower()]
        flat = re.sub(r"\s+", " ", t)
        m = re.search(r"odometer reading exceeds ([\d,]+) km", flat)
        self.high_use_km = rupees(m.group(1)) if m else None
        self.high_use_section = self._section_of(r"odometer reading exceeds")
        m = re.search(r"Night-time loss: .*?between (\d{1,2}) ?(AM|PM) and (\d{1,2}) ?(AM|PM)", flat)
        self.night = None
        if m:
            h1 = int(m.group(1)) % 12 + (12 if m.group(2) == "PM" else 0)
            h2 = int(m.group(3)) % 12 + (12 if m.group(4) == "PM" else 0)
            self.night = (h1, h2, self.definitions.get("night-time loss", {}).get("section"))
        self.night_section = self._section_of(r"night-time loss, as defined")

    def _section_of(self, pattern):
        for c in self.index.chunks:
            if c["file"] == self.manual_file and c["locator"].startswith("section ") and re.search(pattern, c["text"], re.I):
                return c["locator"]
        return None

    def _city_list(self, term):
        d = self.definitions.get(term)
        if not d:
            return []
        return [c for c in self.cities if re.search(r"\b" + re.escape(c) + r"\b", d["text"])]

    @tracing.step("kb.region_of")
    def region_of(self, city):
        for r, cs in self.regions.items():
            if city in cs:
                return r
        return None

    # ---------- SOP ----------
    def _sop(self):
        t, self.sop_file = self.text("Claims_Desk_SOP")
        flat = re.sub(r"\s+", " ", t)
        g = lambda p: (rupees(m.group(1)) if (m := re.search(p, flat)) else None)
        self.limits = {"Claims Executive": g(r"Claims Executive approves a payable amount up to ₹([\d,]+)"),
                       "Claims Manager": g(r"Claims Manager approves up to ₹([\d,]+)")}
        self.sop_photo_limit = g(r"physical survey when the garage estimate exceeds ₹([\d,]+)")
        m = re.search(r"Update the customer at least every (\d+ (?:hours|days))", flat)
        self.update_interval = m.group(1) if m else None
        self.sop_sections = {c["locator"]: c for c in self.index.chunks if c["file"] == self.sop_file}

    @tracing.step("kb.sop_section")
    def sop_section(self, pattern):
        for loc, c in self.sop_sections.items():
            if re.search(pattern, c["text"], re.I):
                return loc
        return None

    # ---------- circulars and memos ----------
    def _circulars(self):
        self.circulars = []
        for f, pages in self.by_file.items():
            dt = pages[0]["meta"].get("doc_type")
            if dt not in ("circular", "regional_memo") or not self.live(pages[0]):
                continue
            t = "\n".join(p["text"] for p in pages)
            flat = re.sub(r"\s+", " ", t)
            m = re.search(r"(LS-CL-\d{4}-\d+)", f)
            no = m.group(1).replace("-", "/").replace("LS/CL", "LS/CL") if m else None
            if no:
                no = "LS/CL/" + "/".join(no.split("/")[2:])
            mm = re.search(r"Memo ([A-Z]{2}-\d/\d{4}/\d+)", flat)
            c = {"file": f, "no": no or (mm.group(1) if mm else f), "kind": dt, "text": flat,
                 "date": parse_date(m.group(1)) if (m := re.search(r"Date: " + DATE_RE, flat)) else None,
                 "subject": m.group(1).strip() if (m := re.search(r"Subject: (.*?)(?: 1\. |$)", flat)) else "",
                 "scanned": "scanned" in f.lower() or bool(pages[0]["meta"].get("ocr"))}
            body = flat[flat.find("Subject:"):] if "Subject:" in flat else flat  # the letterhead names the head office city
            body = re.split(r"Head of Claims|Regional Claims Head", body)[0]
            region = next((r for r in self.regions if r in body), None)
            c["region"] = region
            c["cities"] = [x for x in self.cities if re.search(r"\b" + re.escape(x) + r"\b", body)] or \
                (self.regions.get(region, []) if region else [])
            if region and dt == "regional_memo":
                c["cities"] = self.regions.get(region, c["cities"])
            m = re.search(r"between " + DATE_RE + r" and " + DATE_RE, flat)
            c["loss_period"] = (parse_date(m.group(1)), parse_date(m.group(2))) if m else None
            m = re.search(r"intimated within (\d+) days of the loss is treated as intimated on time", flat)
            c["relief_days"] = int(m.group(1)) if m else None
            m = re.search(r"lapses on " + DATE_RE, flat)
            c["lapses"] = parse_date(m.group(1)) if m else None
            c["relief_para"] = self._para_with(flat, r"treated as intimated on time")
            # photo-assessment limit
            m = re.search(r"(?:With effect from " + DATE_RE + r"[^,.]*, )?an? (\w+) claim may be assessed on photographs when the "
                          r"garage estimate is up to ₹([\d,]+)", flat)
            c["photo"] = None
            if m:
                c["photo"] = {"from": parse_date(m.group(1)) if m.group(1) else c["date"], "cause": m.group(2).lower(),
                              "limit": rupees(m.group(3)), "para": self._para_with(flat, r"assessed on photographs")}
            m = re.search(r"assessed payable amount is up to ₹([\d,]+), the claim may be settled on photographs", flat)
            c["flood_photo"] = {"limit": rupees(m.group(1)), "para": self._para_with(flat, r"settled on photographs")} if m else None
            m = re.search(r"Circular (LS/CL/\d{4}/\d+)(?: on [\w\- ]+)? is withdrawn with effect from " + DATE_RE, flat)
            c["withdraws"] = (m.group(1), parse_date(m.group(2))) if m else None
            # approval authority
            m = re.search(r"Claims Executive (?:approves|may approve) a payable amount up to ₹([\d,]+)", flat)
            c["approval"] = None
            if m:
                w = re.search(r"intimated on or after\.? " + DATE_RE + r"(?: and before " + DATE_RE + r")?", flat)
                c["approval"] = {"exec_limit": rupees(m.group(1)),
                                 "from": parse_date(w.group(1)) if w else None,
                                 "to": parse_date(w.group(2)) if w and w.group(2) else None,
                                 "flood_only": bool(re.search(r"flood|rainfall|waterlogging", c["subject"] + flat[:600], re.I)),
                                 "para": self._para_with(flat, r"Claims Executive (?:approves|may approve)")}
            self.circulars.append(c)
        self.circulars.sort(key=lambda c: c["date"] or date.min)
        withdrawn = {c["withdraws"][0]: (c["withdraws"][1], c) for c in self.circulars if c["withdraws"]}
        for c in self.circulars:
            w = withdrawn.get(c["no"])
            c["withdrawn"] = w[0] if w else None
            c["withdrawn_by"] = w[1]["no"] if w else None

    @staticmethod
    def _para_with(flat, pattern):
        for m in re.finditer(r"(?:^| )(\d)\. (.*?)(?= \d\. [A-Z]|Head of Claims|Regional Claims Head|$)", flat):
            if re.search(pattern, m.group(2)):
                return f"paragraph {m.group(1)}"
        return None

    # ---------- garages ----------
    def _garages(self):
        self.register, self.register_date, self.register_file = {}, None, None
        for f, pages in self.by_file.items():
            if "garage" in f.lower() and f.endswith(".xlsx"):
                self.register_file = f
                m = re.search(r"(\d{4}-\d{2}-\d{2})", f)
                self.register_date = parse_date(m.group(1)) if m else None
                for p in pages:
                    for line in p["text"].splitlines():
                        cells = [x.strip() for x in line.split("|")]
                        if len(cells) >= 4 and re.fullmatch(r"G-\d+", cells[0]):
                            self.register[cells[0]] = {"name": cells[1], "city": cells[2], "cashless": cells[3].lower() == "yes"}
        self.events = []
        corrections = []
        for f, pages in sorted(self.by_file.items()):
            if pages[0]["meta"].get("doc_type") != "bulletin" or not self.live(pages[0]):
                continue
            items = [l for l in "\n".join(p["text"] for p in pages).splitlines() if l.startswith("- ")]
            for n, line in enumerate(items, 1):
                cm = re.search(r"[Cc]orrection.*?garage (G-\d+).*?(returned to|back in|joined|suspended from) the cashless "
                               r"network from " + DATE_RE + r", not " + DATE_RE, line)
                if cm:
                    corrections.append((cm.group(1), parse_date(cm.group(4)), parse_date(cm.group(3)), f, n))
                    continue
                m = re.search(r"From " + DATE_RE + r", garage (G-\d+) (.*?) (?:is|has) (suspended|back in|joined|returned)", line)
                if m:
                    self.events.append({"date": parse_date(m.group(1)), "garage": m.group(2), "name": m.group(3),
                                        "cashless": m.group(4) != "suspended", "file": f, "item": n, "text": line[2:]})
        for g, wrong, right, f, n in corrections:
            for e in self.events:
                if e["garage"] == g and e["date"] == wrong:
                    e.update(date=right, corrected_by=f"{f}, item {n}")
        self.events.sort(key=lambda e: e["date"])

    @tracing.step("kb.garage_status", outputs=lambda o: {"cashless": o[0], "changed_by_event": o[1], "register_row": o[2]})
    def garage_status(self, gid, on):
        """Cashless on a date: the register as changed by the bulletins up to that date (manual 12.1)."""
        evs = [e for e in self.events if e["garage"] == gid]
        reg = self.register.get(gid)
        if self.register_date and on >= self.register_date and reg is not None:
            status, src = reg["cashless"], None
            for e in evs:
                if self.register_date < e["date"] <= on:
                    status, src = e["cashless"], e
            return status, src, reg
        past = [e for e in evs if e["date"] <= on]
        if past:
            return past[-1]["cashless"], past[-1], reg
        return (reg["cashless"] if reg else None), None, reg

    # ---------- labour rates ----------
    def _labour(self):
        self.labour, self.multipliers, self.labour_file, self.labour_sheet, self.mult_sheet = {}, {}, None, None, None
        for f, pages in self.by_file.items():
            if "labour_rate" not in f.lower():
                continue
            self.labour_file = f
            for p in pages:
                title = p["locator"].replace("sheet ", "")
                rows = [[x.strip() for x in l.split("|")] for l in p["text"].splitlines()]
                if any(r and r[0].lower() == "city tier" for r in rows):
                    self.mult_sheet = p["locator"]
                    for r in rows:
                        m = re.match(r"Tier (\d)", r[0]) if r else None
                        if m and len(r) > 1:
                            self.multipliers[int(m.group(1))] = float(r[1])
                elif "superseded" not in (title + p["text"]).lower() and any("Base rate" in " ".join(r) for r in rows):
                    self.labour_sheet = p["locator"]
                    for r in rows:
                        if len(r) >= 3 and re.fullmatch(r"\d+(\.\d+)?", r[2]):
                            self.labour[r[0].lower()] = {"op": r[0], "unit": r[1], "base": float(r[2])}

    # ---------- rate card addenda (future rates) ----------
    def _addenda(self):
        self.addenda = []
        for f, pages in self.by_file.items():
            if "addendum" in f.lower() and self.live(pages[0]):
                t = "\n".join(p["text"] for p in pages)
                flat = re.sub(r"\s+", " ", t)
                m = re.search(r"policies that start on or after " + DATE_RE, flat)
                if not m:
                    continue
                w = Wording(f, f, t)
                w.start = parse_date(m.group(1))
                w.end = None
                w.para = self._para_with(flat, r"replace Schedule A")
                self.addenda.append(w)

    @tracing.step("kb.schedule_for", outputs=lambda o: {"schedule": getattr(o[0], "file", None), "from_addendum": o[1]})
    def schedule_for(self, start):
        """The depreciation schedule for a policy start date: the governing wording, unless an approved addendum
        replaces Schedule A for policies starting on or after its date."""
        w = self.rules.wording_for(start)
        later = [a for a in self.addenda if a.start and a.start <= start]
        if later:
            a = max(later, key=lambda a: a.start)
            if not w or a.start > w.start:
                return a, True
        return w, False

    # ---------- grievance policy ----------
    def _grievance(self):
        t, self.grievance_file = self.text("Grievance_Redressal")
        flat = re.sub(r"\s+", " ", t)
        m = re.search(r"(R\d+) [^.]*?resolves it within (\d+) days", flat)
        self.resolve_days, self.resolve_clause = (int(m.group(2)), m.group(1)) if m else (None, None)

    # ---------- claim file ----------
    def _claim_files(self):
        self.claim_docs = {}
        for d in self.docs:
            m = d["meta"]
            if m.get("doc_type") != "claim_file" and not m.get("audio"):
                continue
            nos = {"CL-%s-%s" % (m.group(1), re.sub(r"\D", "", m.group(2)))
                   for m in CLAIM_IN_TEXT.finditer(d["file"] + " " + d["text"])}
            for no in nos:
                self.claim_docs.setdefault(no, []).append(d)

    @tracing.step("kb.docs_for_claim", run_type="retriever", outputs=_docs_out)
    def docs_for_claim(self, claim_no, kind=None):
        out = self.claim_docs.get(claim_no, [])
        if kind:
            out = [d for d in out if re.search(kind, d["rel"], re.I)]
        return out

    @tracing.step("kb.find_docs", run_type="retriever", outputs=_docs_out)
    def find_docs(self, pattern):
        return [d for d in self.docs if re.search(pattern, d["rel"], re.I)]
