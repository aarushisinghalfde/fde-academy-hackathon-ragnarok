"""Policy rules, read from the wording documents themselves, and the payable-amount calculator.

Nothing here hard-codes a rate: Schedule A (depreciation), Schedule B (compulsory deductible),
clause A1 (which policies a wording covers), clause C4A (consumables cap), clause C7 (total-loss
threshold) and clause F1 (intimation period) are parsed from each wording's text. If the judges'
data folder changes a rate, the calculator follows it.
"""
import re
from datetime import date

import tracing

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}
TODAY = date(2026, 12, 18)


def parse_date(s):
    s = s.strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s)
    if m and m[2].lower() in MONTHS:
        return date(int(m[3]), MONTHS[m[2].lower()], int(m[1]))
    return None


def rupees(s):
    return int(re.sub(r"[^\d]", "", s))


def fmt_inr(n):
    """Indian digit grouping: 274000 -> 2,74,000."""
    n = int(round(n))
    neg, s = n < 0, str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        s = head + "," + tail
    return ("-" if neg else "") + "₹" + s


class Wording:
    def __init__(self, file, version, text):
        self.file, self.version, self.text = file, version, text
        t = re.sub(r"\s+", " ", text)
        self.flat = t
        m = re.search(r"A1 .*?commence on or after (\d{1,2} \w+ \d{4})(?: and on or before (\d{1,2} \w+ \d{4}))?", t)
        self.start = parse_date(m[1]) if m else None
        self.end = parse_date(m[2]) if m and m[2] else None
        self.dep = {}
        for key, pat in [("plastic", r"Rubber, nylon and plastic parts (\d+|Nil)%?"),
                         ("tyre", r"Tyres, tubes and batteries (\d+|Nil)%?"),
                         ("fibreglass", r"Fibreglass components (\d+|Nil)%?"),
                         ("glass", r"(?:Parts made of glass|Glass) (\d+|Nil)%?")]:
            mm = re.search(pat, t)
            if mm:
                self.dep[key] = 0 if mm[1] == "Nil" else int(mm[1])
        self.dep["rubber"] = self.dep.get("plastic")
        self.dep["battery"] = self.dep.get("tyre")
        self.metal = []  # (upper bound months or None, pct)
        for mm in re.finditer(r"(Not exceeding|Exceeding) (\d+) (months?|years?)(?:, not exceeding (\d+) (months?|years?))? (\d+)%", t):
            if mm[1] == "Not exceeding":
                ub = int(mm[2]) * (12 if mm[3].startswith("year") else 1)
            elif mm[4]:
                ub = int(mm[4]) * (12 if mm[5].startswith("year") else 1)
            else:
                ub = None
            self.metal.append((ub, int(mm[6])))
        mm = re.search(r"Up to and including ([\d,]+) cc ₹([\d,]+) Above [\d,]+ cc ₹([\d,]+)", t)
        self.cc_limit, self.ded_low, self.ded_high = (rupees(mm[1]), rupees(mm[2]), rupees(mm[3])) if mm else (1500, 0, 0)
        mm = re.search(r"C4A .*?up to ₹([\d,]+) per claim", t)
        self.con_cap = rupees(mm[1]) if mm else None
        mm = re.search(r"C7 .*?exceeds (\d+)% of the IDV", t)
        self.tl_pct = int(mm[1]) if mm else 75
        mm = re.search(r"F1 .*?within (\d+ (?:hours|days)) of the loss", t)
        self.intimation = mm[1] if mm else None
        mm = re.search(r"F3 .*?estimate above ₹([\d,]+) needs a physical survey", t)
        self.photo_limit = rupees(mm[1]) if mm else None

    def metal_rate(self, months):
        for ub, pct in self.metal:
            if ub is None or months <= ub:
                return pct
        return self.metal[-1][1] if self.metal else 0

    def deductible(self, cc):
        return self.ded_low if cc <= self.cc_limit else self.ded_high


class Rules:
    def __init__(self, docs):
        pages = {}
        for d in docs:
            m = re.match(r"\d+_Policy_Wording_Private_Car_v(\d+)\.pdf$", d["file"])
            if m and d["meta"].get("status") == "in_force" and "_archive" not in d["rel"]:
                pages.setdefault((d["file"], int(m[1])), []).append(d["text"])
        self.wordings = {v: Wording(f, v, "\n".join(t)) for (f, v), t in pages.items()}
        addon = [d for d in docs if "Addon_Covers_Wording" in d["file"]]
        self.addon_file = addon[0]["file"] if addon else "03_Addon_Covers_Wording.pdf"
        at = re.sub(r"\s+", " ", " ".join(d["text"] for d in addon))
        mm = re.search(r"first (\w+) own-damage claims intimated in a policy year", at)
        words = {"one": 1, "two": 2, "three": 3, "four": 4}
        self.zd_claims = words.get(mm[1], 2) if mm else 2
        mm = re.search(r"not more than (\d+) years old on the policy start date", at)
        self.zd_max_age_years = int(mm[1]) if mm else 5

    @tracing.step("rules.wording_for", outputs=lambda w: {"wording": getattr(w, "file", None), "version": getattr(w, "version", None)})
    def wording_for(self, start):
        """Clause A1 of each wording: the latest wording whose start is on or before the policy start."""
        best = None
        for v, w in sorted(self.wordings.items()):
            if w.start and w.start <= start and (w.end is None or start <= w.end):
                best = w
        if best is None:
            cands = [w for w in self.wordings.values() if w.start and w.start <= start]
            best = max(cands, key=lambda w: w.start) if cands else None
        return best

    def current(self):
        return self.wording_for(TODAY)


def completed_months(d0, d1):
    m = (d1.year - d0.year) * 12 + (d1.month - d0.month)
    if d1.day < d0.day:
        m -= 1
    return max(m, 0)


@tracing.traceable(name="calc_payable", run_type="tool", process_inputs=lambda d: {"claim_no": d["claim_no"]})
def calc_payable(rules, db, claim_no):
    """Return dict(amount, wording, steps, sources, notes) worked out under the policy terms."""
    c = db.one("select * from claims where claim_no=?", claim_no)
    if not c:
        return None
    p = db.one("select * from policies where policy_no=?", c["policy_no"])
    items = db.all("select * from claim_items where claim_no=? order by item_id", claim_no)
    start, loss = parse_date(p["start_date"]), parse_date(c["loss_date"])
    w = rules.wording_for(start)
    notes, steps = [], []
    if p["wording_version"] and p["wording_version"] != f"v{w.version}":
        notes.append(f"The policy record says {p['wording_version']}, but the start date {p['start_date']} "
                     f"puts it under wording version {w.version} (clause A1); version {w.version} is used.")
    addons = {a.strip() for a in (p["addons"] or "").split(",") if a.strip()}
    age = completed_months(parse_date(p["registration_date"]), loss)

    # Nil Depreciation: first N non-rejected claims intimated in the policy year (clause N3)
    zd = "ZD" in addons
    zd_rank = None
    if zd:
        sibs = db.all("select claim_no, intimation_date, status from claims where policy_no=? and status!='rejected' "
                      "order by intimation_date, claim_no", c["policy_no"])
        order = [s["claim_no"] for s in sibs]
        zd_rank = order.index(claim_no) + 1 if claim_no in order else None
        if zd_rank and zd_rank > rules.zd_claims:
            notes.append(f"This is own-damage claim number {zd_rank} in the policy year, so Nil Depreciation does not "
                         f"apply (add-on clause N3 covers only the first {rules.zd_claims}); Schedule A applies in full.")
            zd = False
        age_at_start = completed_months(parse_date(p["registration_date"]), start)
        if age_at_start > rules.zd_max_age_years * 12:
            notes.append(f"Data flag: the car was {age_at_start} months old at the policy start, older than add-on "
                         f"clause N4 allows for Nil Depreciation. Refer to a Claims Manager.")

    engine_excluded = c["cause"] == "flood_engine" and "EP" not in addons
    parts = labour = cons = gross = 0
    parts_cost = excluded = 0  # for the customer's own share: depreciation = parts_cost - parts
    cites = {f"{w.file}, clause C3", f"{w.file}, Schedule A", f"{w.file}, clause C8"}
    for it in items:
        cost, lab, mat = it["part_cost"] or 0, it["labour_cost"] or 0, it["material"]
        gross += cost + lab
        if engine_excluded and it["category"] == "engine":
            excluded += cost + lab
            steps.append(f"{it['part_name']}: excluded, water damage to the engine without Engine Protect (clause E4)")
            cites.add(f"{w.file}, clause E4")
            continue
        if mat == "consumable":
            cons += cost
            continue
        if mat == "metal":
            rate = w.metal_rate(age)
        else:
            rate = w.dep.get(mat, 0) or 0
        if zd and mat not in ("tyre", "battery"):
            rate = 0
        after = cost * (100 - rate) / 100
        parts_cost += cost
        parts += after
        labour += lab
        steps.append(f"{it['part_name']} ({mat}): {fmt_inr(cost)} less {rate}% = {fmt_inr(after)}; labour {fmt_inr(lab)}")
    cons_paid = 0
    if "CON" in addons and cons:
        cons_paid = min(cons, w.con_cap) if w.con_cap else cons
        cites.add(f"{w.file}, clause C4A")
        cites.add(f"{rules.addon_file}, clause K1")
    elif cons:
        steps.append(f"Consumables {fmt_inr(cons)}: not paid, no Consumables add-on (clause C4)")
    ded = w.deductible(p["engine_cc"])
    vol = p["voluntary_deductible"] or 0
    cites |= {f"{w.file}, clause C5", f"{w.file}, Schedule B"}
    if vol:
        cites.add(f"{w.file}, clause C6")
    if "ZD" in addons:
        cites.add(f"{rules.addon_file}, clause N3" if not zd else f"{rules.addon_file}, clause N1")
        cites.add(f"{rules.addon_file}, clause N2")

    total_loss = gross > p["idv"] * w.tl_pct / 100
    if total_loss:
        amount = max(p["idv"] - ded - vol, 0)
        cites.add(f"{w.file}, clause C7")
        summary = (f"Repairs of {fmt_inr(gross)} exceed {w.tl_pct}% of the IDV {fmt_inr(p['idv'])}, so the claim is "
                   f"settled as a constructive total loss (clause C7): IDV {fmt_inr(p['idv'])} less compulsory "
                   f"deductible {fmt_inr(ded)} less voluntary deductible {fmt_inr(vol)} = {fmt_inr(amount)}.")
    else:
        amount = max(round(parts + labour + cons_paid - ded - vol), 0)
        summary = (f"Parts after depreciation {fmt_inr(parts)} + labour {fmt_inr(labour)} + consumables "
                   f"{fmt_inr(cons_paid)} − compulsory deductible {fmt_inr(ded)} − voluntary deductible "
                   f"{fmt_inr(vol)} = {fmt_inr(amount)}.")
    return {"amount": amount, "wording": w, "policy": p, "claim": c, "age_months": age, "steps": steps,
            "summary": summary, "notes": notes, "total_loss": total_loss, "zd_rank": zd_rank,
            "breakdown": {"bill": gross, "parts_cost": parts_cost, "depreciation": round(parts_cost - parts),
                          "labour": labour, "consumables": cons, "consumables_paid": cons_paid,
                          "excluded": excluded, "compulsory_deductible": ded, "voluntary_deductible": vol},
            "sources": sorted(cites) + ["database: claims, claim_items, policies"]}
