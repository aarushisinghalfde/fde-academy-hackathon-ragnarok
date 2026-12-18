"""Routing tests: IDs in any format, questions about 'my claims', a claim question without a number, and the honest
fallback. Run: python eval/test_routing.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ["LLM_CHAIN"] = ""  # no model: also exercises the no-model fallback

import app as A  # noqa: E402
from answer import canonical_ids  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

cl = TestClient(A.app)
db = A.KBASE.db
EXEC = {"id": "ST-003", "role": "claims_executive"}


def ask(q, user, conv=None):
    return cl.post("/ask", json={"question": q, "user": user, "conversation_id": conv}, headers={"X-Trace": "1"}).json()


def customer_with(n):
    return db.one("select p.customer_id from claims c join policies p using(policy_no) group by p.customer_id "
                  "having count(*) = ? order by p.customer_id limit 1", n)["customer_id"]


TESTS = []
test = lambda f: TESTS.append(f) or f


@test
def ids_in_any_format():
    for q, want in [("CL260004802", "CL-26-0004802"), ("cl 26 0004802", "CL-26-0004802"), ("CL-26-4802", "CL-26-0004802"),
                    ("CL 26 000 4802", "CL-26-0004802")]:
        assert canonical_ids(q)[0] == want, q
    assert canonical_ids("LSPC26015836")[1] == "LS-PC-26-015836"
    assert canonical_ids("is g 114 cashless")[2] == "G-114"


@test
def unhyphenated_claim_routes_to_calculator():
    c = db.one("select claim_no from claims where status='assessed' limit 1")["claim_no"]
    r = ask("Work out the payable amount on " + c.replace("-", ""), EXEC)
    assert isinstance(r["value"], int) and r["trace"]["deterministic"], r


@test
def my_claim_details_one_claim():
    cu = customer_with(1)
    claim = db.one("select c.claim_no from claims c join policies p using(policy_no) where p.customer_id=?", cu)["claim_no"]
    r = ask("What are my claim details", {"id": cu, "role": "customer"})
    assert claim in r["answer"] and not r["refused"], r


@test
def my_claims_several_lists_them():
    cu = customer_with(2)
    claims = [x["claim_no"] for x in db.all("select c.claim_no from claims c join policies p using(policy_no) where p.customer_id=?", cu)]
    r = ask("show my claims", {"id": cu, "role": "customer"})
    assert all(c in r["answer"] for c in claims), r


@test
def claim_question_without_number_asks_which():
    r = ask("Work out the payable amount on the claim", EXEC)
    assert "which claim" in r["answer"].lower() and r["value"] is None


@test
def bare_claim_number_gives_summary():
    c = db.one("select claim_no from claims limit 1")["claim_no"]
    r = ask(c, EXEC)
    assert c in r["answer"] and r["trace"]["route"] == "database: claim summary", r


@test
def no_model_fallback_is_honest():
    r = ask("What does LaneSure say about windscreen chips on vintage cars?", EXEC)
    assert r["value"] in (None, "not_found") and not r["trace"]["llm_answered"], r


if __name__ == "__main__":
    bad = 0
    for t in TESTS:
        try:
            t(); print("PASS ", t.__name__)
        except AssertionError as e:
            bad += 1; print("FAIL ", t.__name__, str(e)[:300])
    print(f"\n{len(TESTS) - bad} of {len(TESTS)} routing tests passed")
    sys.exit(1 if bad else 0)
