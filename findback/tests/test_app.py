"""End-to-end automated tests for FindBack."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_findback.db"
    os.environ["FINDBACK_DB_PATH"] = str(db_file)

    from app.main import app

    with TestClient(app) as tc:
        yield tc

    os.environ.pop("FINDBACK_DB_PATH", None)


def test_public_pages_and_health(client: TestClient):
    assert client.get("/api/health").json()["status"] == "ok"

    for path in ("/", "/browse", "/report", "/qr-hub", "/login", "/register"):
        resp = client.get(path)
        assert resp.status_code == 200, f"Failed on {path}"
        assert "FindBack" in resp.text


def test_auth_register_login_and_demo_roles(client: TestClient):
    # Register a new campus student
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Ananya Rao",
            "email": "ananya.rao@campus.edu",
            "password": "password123",
            "role": "student",
            "department": "Data Science",
            "campus_id": "DS2025-019",
        },
    )
    assert reg.status_code == 200
    assert reg.json()["ok"] is True

    # Student should be able to open dashboard, redirected from /admin
    assert client.get("/dashboard").status_code == 200
    admin_redirect = client.get("/admin", follow_redirects=False)
    assert admin_redirect.status_code == 302

    # Logout and demo login as Campus Security Desk (admin)
    assert client.post("/api/auth/logout").status_code == 200
    demo_admin = client.post("/api/auth/demo", json={"role": "admin"})
    assert demo_admin.status_code == 200
    assert demo_admin.json()["redirect"] == "/admin"
    assert client.get("/admin").status_code == 200


def test_smart_auto_matching_and_item_creation(client: TestClient):
    # Sign in as student
    assert client.post("/api/auth/demo", json={"role": "student"}).status_code == 200

    # Live preview against seeded Central Library Casio calculator
    preview = client.post(
        "/api/items/match-preview",
        json={
            "report_type": "lost",
            "title": "Casio fx-991EX Scientific Calculator",
            "description": "Black Casio calculator left at Central Library reading desk",
            "category": "Electronics",
            "campus_zone": "Central Library",
            "brand": "Casio",
            "item_color": "Black",
            "date_occurred": "2026-12-06",
        },
    )
    assert preview.status_code == 200
    matches = preview.json()["matches"]
    assert len(matches) >= 1
    assert matches[0]["match_score"] >= 70
    assert "Casio" in matches[0]["title"]

    # Submit a new Found item matching seeded Boys Hostel keys
    create_resp = client.post(
        "/api/items",
        data={
            "report_type": "found",
            "title": "Godrej Hostel Keys on Red Lanyard",
            "description": "Found a set of 3 keys with a red college fest lanyard near Boys Hostel entrance.",
            "category": "Keys & Access",
            "campus_zone": "Boys Hostel",
            "location_detail": "Block 3 Gate",
            "item_color": "Red",
            "brand": "Godrej",
            "date_occurred": "2026-12-06",
            "custody_location": "Hostel Warden Office",
            "verification_question": "What room number is stamped on the key?",
        },
    )
    assert create_resp.status_code == 200
    payload = create_resp.json()
    assert payload["ok"] is True
    assert payload["item"]["status"] == "in_custody"
    assert len(payload["matches"]) >= 1
    assert payload["matches"][0]["match_score"] >= 65

    item_id = payload["item"]["id"]
    # Verify item detail page & QR PNG work
    assert client.get(f"/items/{item_id}").status_code == 200
    qr_png = client.get(f"/api/qr/item/{item_id}.png")
    assert qr_png.status_code == 200
    assert qr_png.headers["content-type"] == "image/png"
    assert qr_png.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_personal_asset_qr_tag_and_public_scan_alert(client: TestClient):
    # Sign in as student and mint a new personal QR tag
    assert client.post("/api/auth/demo", json={"role": "student"}).status_code == 200
    tag_resp = client.post(
        "/api/tags",
        json={
            "asset_name": "Sony WH-1000XM5 Headphones",
            "category": "Electronics",
            "brand": "Sony",
            "color": "Silver",
            "preferred_dropoff": "Central Library Desk",
            "public_note": "Please hand in at the Library Desk!",
        },
    )
    assert tag_resp.status_code == 200
    tag_code = tag_resp.json()["tag"]["tag_code"]

    # QR PNG generation
    qr_resp = client.get(f"/api/qr/tag/{tag_code}.png")
    assert qr_resp.status_code == 200
    assert qr_resp.content[:8] == b"\x89PNG\r\n\x1a\n"

    # Log out — a finder scanning the physical QR sticker does NOT need to be signed in!
    client.post("/api/auth/logout")
    scan_page = client.get(f"/t/{tag_code}")
    assert scan_page.status_code == 200
    assert "Sony WH-1000XM5 Headphones" in scan_page.text
    # Owner email/phone must NOT leak on public tag scan page
    assert "aarav.sharma@campus.edu" not in scan_page.text

    # Finder submits a safe alert
    alert_resp = client.post(
        f"/api/tags/{tag_code}/found-alert",
        json={
            "finder_name": "Sneha (2nd Year)",
            "finder_contact": "",
            "found_zone": "Central Library",
            "dropoff_status": "Central Library Desk",
            "message": "Found your Sony headphones on 3rd floor desk, left with librarian!",
            "create_found_report": True,
        },
    )
    assert alert_resp.status_code == 200
    linked_item_id = alert_resp.json()["linked_item_id"]
    assert linked_item_id is not None

    # Lookup API resolves the tag code cleanly
    lookup = client.get(f"/api/lookup/{tag_code}")
    assert lookup.status_code == 200
    assert lookup.json()["redirect"] == f"/t/{tag_code}"


def test_claim_messaging_and_qr_handover_verification_flow(client: TestClient):
    # Find seeded found calculator (FB-F-2081)
    items = client.get("/api/items", params={"q": "FB-F-2081"}).json()["items"]
    assert len(items) == 1
    found_calc_id = items[0]["id"]

    # 1. Student (Aarav) submits a private claim on Meera's found calculator
    assert client.post("/api/auth/demo", json={"role": "student"}).status_code == 200
    claim_resp = client.post(
        f"/api/items/{found_calc_id}/claims",
        json={
            "proof_answer": "Initials A.S. scratched inside the sliding cover",
            "notes": "Can pick up from Central Library Desk at 5 PM",
        },
    )
    assert claim_resp.status_code == 200
    claim_id = claim_resp.json()["claim_id"]

    # Student sends safe in-app message
    msg_resp = client.post(f"/api/claims/{claim_id}/messages", json={"body": "Hi, I can drop by after class!"})
    assert msg_resp.status_code == 200

    # 2. Library Staff (Meera) approves the claim -> generates Handover QR & PIN
    assert client.post("/api/auth/demo", json={"role": "staff"}).status_code == 200
    approve_resp = client.post(f"/api/claims/{claim_id}/decision", json={"decision": "approve"})
    assert approve_resp.status_code == 200
    handover_code = approve_resp.json()["handover_code"]
    handover_pin = approve_resp.json()["handover_pin"]
    assert handover_code.startswith("FB-HND-")
    assert len(handover_pin) == 6

    # Handover QR PNG & verification page load cleanly
    assert client.get(f"/api/qr/handover/{handover_code}.png").status_code == 200
    assert client.get(f"/verify/{handover_code}").status_code == 200

    # 3. Verify wrong PIN fails, correct PIN completes handover and marks item recovered
    bad_verify = client.post("/api/handover/verify", json={"handover_code": handover_code, "pin": "000000"})
    assert bad_verify.status_code == 400

    good_verify = client.post("/api/handover/verify", json={"handover_code": handover_code, "pin": handover_pin})
    assert good_verify.status_code == 200
    assert good_verify.json()["ok"] is True

    # Confirm item status is now 'recovered'
    updated_items = client.get("/api/items", params={"q": "FB-F-2081"}).json()["items"]
    assert updated_items[0]["status"] == "recovered"


def test_campus_zone_poster_qr(client: TestClient):
    resp = client.get("/api/qr/poster.png", params={"zone": "Central Library", "report_type": "found"})
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content[:8] == b"\x89PNG\r\n\x1a\n"
