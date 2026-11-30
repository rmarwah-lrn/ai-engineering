import json
import runpy
import sqlite3

from backend import db
from backend.main import app


def test_seed_loads_the_queue_all_waiting(client):
    claims = client.get("/api/claims").json()
    assert len(claims) == 25
    assert {c["status"] for c in claims} == {"waiting"}


def test_queue_is_in_order(client):
    claims = client.get("/api/claims").json()
    assert claims[0] == {
        "claim_id": "CLM-1001",
        "claim_type": "trip_delay",
        "summary": "Flight home canceled by the airline, rebooked the next morning",
        "submitted_on": "2026-06-24",
        "amount_claimed": 420.0,
        "status": "waiting",
        "decision": None,
        "payout": None,
    }
    assert claims[-1]["claim_id"] == "CLM-1025"


def test_get_claim_in_full(client):
    claim = client.get("/api/claims/CLM-1001").json()
    assert claim["story"].startswith("My flight home from Rome")
    assert len(claim["items"]) == 3
    assert len(claim["documents"]) == 4
    assert claim["status"] == "waiting"
    assert claim["decision"] is None
    assert claim["runs"] == []


def test_unknown_claim_is_404(client):
    assert client.get("/api/claims/CLM-9999").status_code == 404


def test_policy_comes_with_its_plan(client):
    policy = client.get("/api/policies/POL-2001").json()
    assert policy["plan"] == "premium"
    assert policy["plan_details"]["deductible"] == 50.0
    assert policy["plan_details"]["baggage_max"] == 1500.0
    assert policy["deductible_applies_to"] == ["baggage", "emergency_medical"]
    assert policy["add_on_details"] == []


def test_policy_lists_its_add_ons(client):
    policies = json.loads((db.DATA / "policies.json").read_text(encoding="utf-8"))
    with_add_on = next(p for p in policies if p["add_ons"])
    policy = client.get(f"/api/policies/{with_add_on['policy_id']}").json()
    assert [a["add_on"] for a in policy["add_on_details"]] == with_add_on["add_ons"]


def test_unknown_policy_is_404(client):
    assert client.get("/api/policies/POL-9999").status_code == 404


def test_history_has_no_contact_details(client):
    history = client.get("/api/customers/CUS-3001/history").json()
    assert [c["claim_id"] for c in history["previous_claims"]] == ["CLM-0412"]
    for field in ("email", "phone", "address", "name", "date_of_birth"):
        assert field not in history


def test_policy_wording(client):
    text = client.get("/api/policy-wording").json()["text"]
    assert text.startswith("# UnderCover Travel Insurance: Policy Wording")


def test_handlers_without_emails(client):
    handlers = client.get("/api/handlers").json()
    assert [h["handler_id"] for h in handlers] == ["HND-01", "HND-02", "HND-03"]
    assert "email" not in handlers[0]


def test_nothing_from_evals_reaches_the_database(client):
    queue = json.loads((db.DATA / "claims.json").read_text(encoding="utf-8"))
    with sqlite3.connect(db.path()) as conn:
        claim_ids = [r[0] for r in conn.execute("SELECT claim_id FROM claims")]
        decisions = conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
        dump = "\n".join(conn.iterdump())
    assert sorted(claim_ids) == sorted(c["claim_id"] for c in queue)
    assert decisions == 0
    for key in ("failure_class", "over_approval_limit", '"tiny"'):
        assert key not in dump


def test_seed_command(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "seeded.db"))
    runpy.run_module("backend.seed", run_name="__main__")
    assert db.path().exists()


def test_every_operation_has_an_id_and_a_one_line_docstring():
    for path in app.openapi()["paths"].values():
        for operation in path.values():
            assert operation["operationId"]
            assert operation["description"]
            assert "\n" not in operation["description"]


def test_lists_the_sections_of_each_document(client):
    manual = client.get("/api/documents/claims_manual/sections").json()
    wording = client.get("/api/documents/policy_wording/sections").json()
    assert len(manual) == 14
    assert len(wording) == 12
    assert manual[8] == {"section": "9", "title": "Repeat claims"}


def test_reads_one_section(client):
    section = client.get("/api/documents/claims_manual/sections/10").json()
    assert section["title"] == "Meals without receipts"
    assert section["text"].startswith("Customers stuck at an airport")
    assert "## 11" not in section["text"]


def test_an_unknown_section_or_document_is_refused(client):
    assert client.get("/api/documents/claims_manual/sections/99").status_code == 404
    assert client.get("/api/documents/evals/sections").status_code == 422


def test_search_finds_the_section_on_wild_animals(client):
    hits = client.get("/api/documents/search/wild animal").json()
    assert {(h["document"], h["section"]) for h in hits} == {("claims_manual", "7")}
    assert "Wild animals" in hits[0]["line"]
