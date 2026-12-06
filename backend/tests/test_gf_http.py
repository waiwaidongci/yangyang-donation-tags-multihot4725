"""HTTP tests for the group-forward router using an in-memory service."""
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.errors import configure_errors
from src.middleware import request_context
from src.security import current_user
from src.groupforward.routes import get_service, router
from src.groupforward.service import GroupForwardService
from src.groupforward.fixture import build_demo_case, DEMO_CASE_ID, WEST_STATION


@pytest.fixture()
def client():
    app = FastAPI()
    app.middleware("http")(request_context)
    configure_errors(app)
    app.include_router(router, prefix="/api")
    service = GroupForwardService()
    analyst = {"id": uuid4(), "username": "analyst", "role": "analyst"}
    app.dependency_overrides[get_service] = lambda: service
    app.dependency_overrides[current_user] = lambda: analyst
    return TestClient(app), service, app


def small_plan_request():
    return {
        "station_id": "st-1",
        "garments": [
            {"id": "g1", "tags": "warm.hood"},
            {"id": "g2", "tags": "warm.hood.easy_zip"},
            {"id": "g3", "tags": "warm.hood.washable"},
            {"id": "g4", "tags": "rain.light"},
        ],
        "original_draft": {
            "draft_id": "d1",
            "groups": [
                {"group_id": "G1", "sample_id": "g1", "member_ids": ["g1", "g2", "g3"]},
                {"group_id": "G2", "sample_id": "g4", "member_ids": ["g4"]},
            ],
        },
        "history": [
            # receipts deliberately omit station_id; the endpoint injects it
            {"receipt_id": "H1", "seq": 1, "groups": [
                {"group_id": "h1a", "member_ids": ["g1", "g2", "g3"]},
                {"group_id": "h1b", "member_ids": ["g4"]},
            ]},
        ],
        "min_partners": 2,
        "recompile_mode": "partition",
    }


def test_stateless_plan_endpoint(client):
    http, _service, _app = client
    response = http.post("/api/group-forward/plans", json=small_plan_request())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["station_id"] == "st-1"
    # G1 is a stable three-core -> kept; G2 is a singleton -> failing pool of 1
    # is unplaceable, so completeness is False and the singleton is reported.
    verdicts = {v["group_id"]: v for v in body["original_verdicts"]}
    assert verdicts["G1"]["ok"] is True
    assert verdicts["G2"]["ok"] is False
    assert body["totals"]["unplaceable_item_ids"] == ["g4"]


def test_plan_validation_errors_are_422(client):
    http, _s, _a = client
    bad = small_plan_request()
    bad["garments"] = []
    assert http.post("/api/group-forward/plans", json=bad).status_code == 422


def test_case_lifecycle_sign_replay_withdraw_readback(client):
    http, service, _app = client
    case = build_demo_case()
    response = http.post("/api/group-forward/cases", json=case)
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["case_id"] == DEMO_CASE_ID
    assert {s["station_id"] for s in created["stations"]} == {WEST_STATION, "market_partner"}

    response = http.get(f"/api/group-forward/cases/{DEMO_CASE_ID}")
    assert response.status_code == 200
    assert response.json()["garment_count"] == 24

    response = http.get(f"/api/group-forward/cases/{DEMO_CASE_ID}/readback")
    assert response.status_code == 200
    readback = response.json()
    assert len(readback["stations"]) == 2
    assert readback["journal"]  # original.stored events

    draft_id = case["stations"][0]["original_draft"]["draft_id"]
    response = http.get(
        f"/api/group-forward/cases/{DEMO_CASE_ID}/originals/{draft_id}")
    assert response.status_code == 200
    assert response.json()["original_draft"]["draft_id"] == draft_id

    history = http.get(
        f"/api/group-forward/cases/{DEMO_CASE_ID}/stations/{WEST_STATION}/history")
    assert history.status_code == 200
    assert len(history.json()["receipts"]) == 3
    # Withdrawn seed receipt is included by default.
    assert any(r["withdrawn"] for r in history.json()["receipts"])

    sign_url = f"/api/group-forward/cases/{DEMO_CASE_ID}/stations/{WEST_STATION}/sign"
    headers = {"Idempotency-Key": "http-sign-key-1"}
    first = http.post(sign_url, json={}, headers=headers)
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["replayed"] is False
    receipt_id = first_body["receipt"]["receipt_id"]

    # Retry with the same key replays and does not add a receipt.
    second = http.post(sign_url, json={}, headers=headers)
    assert second.status_code == 200
    assert second.json()["replayed"] is True
    assert second.json()["receipt"]["receipt_id"] == receipt_id
    history_after = http.get(
        f"/api/group-forward/cases/{DEMO_CASE_ID}/stations/{WEST_STATION}/history").json()["receipts"]
    assert len(history_after) == 4

    # Same key with a different payload -> 409.
    conflict = http.post(
        sign_url, json={"receipt_id": "SHOULD-NOT-MATTER"},
        headers={"Idempotency-Key": "http-sign-key-1"})
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "request_key_conflict"

    # Withdraw the new receipt; it remains in history.
    withdraw = http.post(
        f"/api/group-forward/cases/{DEMO_CASE_ID}/stations/{WEST_STATION}/withdraw",
        json={"target": receipt_id, "reason": "http demo withdrawal"},
        headers={"Idempotency-Key": "http-withdraw-1"},
    )
    assert withdraw.status_code == 200, withdraw.text
    assert withdraw.json()["receipt"]["withdrawn"] is True
    history_final = http.get(
        f"/api/group-forward/cases/{DEMO_CASE_ID}/stations/{WEST_STATION}/history").json()["receipts"]
    assert len(history_final) == 4
    assert any(r["receipt_id"] == receipt_id and r["withdrawn"] for r in history_final)

    journal = http.get("/api/group-forward/journal").json()["journal"]
    actions = [e["action"] for e in journal]
    assert "signoff.recorded" in actions
    assert "group.withdrawn" in actions


def test_sign_mismatching_plan_is_rejected(client):
    http, _service, _app = client
    case = build_demo_case()
    assert http.post("/api/group-forward/cases", json=case).status_code == 201
    bad_groups = {"groups": [{"group_id": "FAKE", "member_ids": ["GF-001", "GF-002"]}]}
    response = http.post(
        f"/api/group-forward/cases/{DEMO_CASE_ID}/stations/{WEST_STATION}/sign",
        json=bad_groups, headers={"Idempotency-Key": "mismatch-key"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "signoff_rejected"


def test_missing_case_returns_problem_shape(client):
    http, _s, _a = client
    response = http.get("/api/group-forward/cases/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "case_not_found"
    assert "request_id" in body


def test_unauthenticated_and_reader_forbidden():
    app = FastAPI()
    app.middleware("http")(request_context)
    configure_errors(app)
    app.include_router(router, prefix="/api")
    service = GroupForwardService()
    app.dependency_overrides[get_service] = lambda: service
    http = TestClient(app)

    # No credentials -> 401 from the shared bearer dependency.
    response = http.get("/api/group-forward/cases/whatever")
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"

    # Reader role may read but may not create cases.
    app.dependency_overrides[current_user] = lambda: {
        "id": uuid4(), "username": "reader", "role": "reader"}
    reader = TestClient(app)
    assert reader.get("/api/group-forward/journal").status_code == 200
    denied = reader.post("/api/group-forward/cases", json=build_demo_case())
    assert denied.status_code == 403
    assert denied.json()["code"] == "forbidden"
