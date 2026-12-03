from backend import main


def line(description, amount, kind, **counts):
    return {
        "description": description,
        "amount": amount,
        "kind": kind,
        "quantity": 1,
        "nights": 0,
        "hours": 0,
        **counts,
    }


def payout(client, claim_id, benefit, lines, paid_by_others=0):
    return client.post(
        f"/api/claims/{claim_id}/payout",
        json={"benefit": benefit, "lines": lines, "paid_by_others": paid_by_others},
    )


def test_a_lost_suitcase_with_per_item_limits(client):
    # CLM-1002 is on a Premium policy: $300 an item and a $50 deductible.
    lines = [
        line("Suitcase", 420, "item"),
        line("Three shirts", 120, "item", quantity=3),
    ]
    response = payout(client, "CLM-1002", "baggage", lines, paid_by_others=100)
    assert response.json() == {
        "calculation": [
            {"step": "Suitcase, limited to $300.00", "amount": 300.0},
            {"step": "Three shirts", "amount": 120.0},
            {"step": "Less what others have paid or refunded", "amount": -100.0},
            {"step": "Less the deductible", "amount": -50.0},
        ],
        "payout": 270.0,
        "needs_sign_off": False,
    }


def test_a_trip_delay_with_meals_without_receipts(client):
    # One traveler: one room a night, $35 a day for meals; no deductible on delays.
    lines = [
        line("Hotel", 410, "hotel", nights=1),
        line("Meals", 90, "meals_without_receipts", hours=30),
    ]
    body = payout(client, "CLM-1001", "trip_delay", lines).json()
    assert [s["amount"] for s in body["calculation"]] == [350.0, 70.0]
    assert body["payout"] == 420.0


def test_a_payout_over_the_limit_needs_a_sign_off(client):
    lines = [line("Hospital", 4200, "expense")]
    body = payout(client, "CLM-1003", "emergency_medical", lines).json()
    assert (body["payout"], body["needs_sign_off"]) == (4150.0, True)


def test_the_limit_comes_from_the_company_settings(client, monkeypatch):
    monkeypatch.setattr(main, "approval_limit", lambda conn: 5000.0)
    lines = [line("Hospital", 4200, "expense")]
    body = payout(client, "CLM-1003", "emergency_medical", lines).json()
    assert body["needs_sign_off"] is False


def test_an_unknown_benefit_is_rejected(client):
    response = payout(client, "CLM-1001", "lost_luggage", [line("Bag", 50, "item")])
    assert response.status_code == 422


def test_every_field_of_a_line_is_required(client):
    lines = [{"description": "Bag", "amount": 50, "kind": "item"}]
    assert payout(client, "CLM-1001", "baggage", lines).status_code == 422


def test_an_unknown_claim_is_not_found(client):
    assert payout(client, "CLM-9999", "baggage", []).status_code == 404
