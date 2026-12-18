"""The payable calculator against every payable LaneSure recorded: approved and settled claims carry the amount a
person approved. Run: python eval/check_calculator.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ["LANGSMITH_TRACING"] = "false"
from kb import KB  # noqa: E402
from rules import calc_payable  # noqa: E402

kb = KB(os.environ.get("DATA_DIR", os.path.join(ROOT, "data")))
rows = kb.db.all("select claim_no, payable_amount from claims where payable_amount is not null")
bad = [(r["claim_no"], r["payable_amount"], calc_payable(kb.rules, kb.db, r["claim_no"])["amount"]) for r in rows
       if abs(calc_payable(kb.rules, kb.db, r["claim_no"])["amount"] - r["payable_amount"]) > 1]
print(f"calculator matches the recorded payable on {len(rows) - len(bad)} of {len(rows)} approved/settled claims")
for b in bad[:20]:
    print("  differs:", b)
sys.exit(1 if bad else 0)
