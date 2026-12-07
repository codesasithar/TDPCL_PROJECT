"""JSON REST API routes and QR code image endpoints for FindBack."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Optional
from urllib.parse import quote_plus

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.auth import (
    clear_session_cookie,
    get_current_user,
    hash_password,
    require_admin,
    require_user,
    set_session_cookie,
    verify_password,
)
from app.constants import CAMPUS_ZONES, CATEGORIES, CUSTODY_LOCATIONS
from app.database import db_session, utc_now
from app.matching import find_matches_for_item, preview_matches_for_draft
from app.qr_utils import generate_code, generate_pin, make_qr_png

router = APIRouter(prefix="/api", tags=["api"])

UPLOAD_DIR = Path(__file__).resolve().parent.parent / "static" / "uploads"
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB


def _base_url(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def _create_notification(conn, user_id: int, title: str, body: str, link: str = "/dashboard", kind: str = "info") -> None:
    conn.execute(
        """
        INSERT INTO notifications (user_id, title, body, link, kind, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, 0, ?)
        """,
        (user_id, title, body, link, kind, utc_now()),
    )


# ---------------------------------------------------------------------------
# Auth Endpoints
# ---------------------------------------------------------------------------

class RegisterPayload(BaseModel):
    full_name: str
    email: str
    password: str
    role: str = "student"
    department: str = ""
    campus_id: str = ""
    phone: str = ""


class LoginPayload(BaseModel):
    email: str
    password: str


class DemoLoginPayload(BaseModel):
    role: str  # student | staff | admin


@router.post("/auth/register")
def api_register(payload: RegisterPayload, response: Response):
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid college or institutional email address.")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    if len(payload.full_name.strip()) < 2:
        raise HTTPException(status_code=400, detail="Please enter your full name.")

    role = payload.role if payload.role in ("student", "staff") else "student"

    with db_session() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")

        cur = conn.execute(
            """
            INSERT INTO users (full_name, email, password_hash, role, department, campus_id, phone, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.full_name.strip(),
                email,
                hash_password(payload.password),
                role,
                payload.department.strip(),
                payload.campus_id.strip(),
                payload.phone.strip(),
                utc_now(),
            ),
        )
        user_id = cur.lastrowid
        _create_notification(
            conn,
            user_id,
            "Welcome to FindBack!",
            "Register your everyday belongings to generate printable QR tags, or browse campus reports anytime.",
            "/my-assets",
            "info",
        )

    set_session_cookie(response, user_id)
    return {"ok": True, "user_id": user_id, "redirect": "/dashboard"}


@router.post("/auth/login")
def api_login(payload: LoginPayload, response: Response):
    email = payload.email.strip().lower()
    with db_session() as conn:
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not user or not verify_password(payload.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password.")

    set_session_cookie(response, user["id"])
    redirect = "/admin" if user["role"] == "admin" else "/dashboard"
    return {"ok": True, "role": user["role"], "redirect": redirect}


@router.post("/auth/demo")
def api_demo_login(payload: DemoLoginPayload, response: Response):
    demo_emails = {
        "student": "aarav.sharma@campus.edu",
        "staff": "meera.nair@campus.edu",
        "admin": "security.desk@campus.edu",
    }
    email = demo_emails.get(payload.role)
    if not email:
        raise HTTPException(status_code=400, detail="Unknown demo role.")
    with db_session() as conn:
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="Demo user not available.")
    set_session_cookie(response, user["id"])
    redirect = "/admin" if user["role"] == "admin" else "/dashboard"
    return {"ok": True, "user": {"full_name": user["full_name"], "role": user["role"]}, "redirect": redirect}


@router.post("/auth/logout")
def api_logout(response: Response):
    clear_session_cookie(response)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Items & Smart Auto-Matching
# ---------------------------------------------------------------------------

class MatchPreviewPayload(BaseModel):
    report_type: str = "lost"
    title: str = ""
    description: str = ""
    category: str = ""
    campus_zone: str = ""
    location_detail: str = ""
    item_color: str = ""
    brand: str = ""
    date_occurred: str = ""


@router.get("/items")
def api_list_items(
    report_type: Optional[str] = None,
    category: Optional[str] = None,
    zone: Optional[str] = None,
    status_filter: Optional[str] = None,
    q: Optional[str] = None,
):
    clauses = ["1=1"]
    params: list = []

    if report_type in ("lost", "found"):
        clauses.append("i.report_type = ?")
        params.append(report_type)
    if category:
        clauses.append("i.category = ?")
        params.append(category)
    if zone:
        clauses.append("i.campus_zone = ?")
        params.append(zone)
    if status_filter:
        clauses.append("i.status = ?")
        params.append(status_filter)
    else:
        clauses.append("i.status != 'archived'")
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(i.title LIKE ? OR i.description LIKE ? OR i.brand LIKE ? OR i.item_color LIKE ? OR i.campus_zone LIKE ? OR i.reference_code LIKE ?)"
        )
        params.extend([like] * 6)

    where_sql = " AND ".join(clauses)
    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT i.*, u.full_name AS reporter_name, u.role AS reporter_role
            FROM items i
            JOIN users u ON u.id = i.reporter_id
            WHERE {where_sql}
            ORDER BY CASE WHEN i.status = 'recovered' THEN 1 ELSE 0 END, i.created_at DESC
            """,
            params,
        ).fetchall()
        return {"items": [dict(r) for r in rows]}


@router.post("/items/match-preview")
def api_match_preview(payload: MatchPreviewPayload):
    if not payload.title.strip() and not payload.category.strip():
        return {"matches": []}
    with db_session() as conn:
        matches = preview_matches_for_draft(conn, payload.model_dump(), min_score=32, limit=4)
        return {"matches": matches}


@router.post("/items")
async def api_create_item(
    request: Request,
    report_type: str = Form(...),
    title: str = Form(...),
    description: str = Form(...),
    category: str = Form(...),
    campus_zone: str = Form(...),
    location_detail: str = Form(""),
    item_color: str = Form(""),
    brand: str = Form(""),
    date_occurred: str = Form(...),
    custody_location: str = Form(""),
    verification_question: str = Form(""),
    photo: Optional[UploadFile] = File(None),
):
    user = require_user(request)
    if report_type not in ("lost", "found"):
        raise HTTPException(status_code=400, detail="report_type must be 'lost' or 'found'.")
    if not title.strip() or not description.strip():
        raise HTTPException(status_code=400, detail="Title and description are required.")

    image_path = ""
    if photo and photo.filename:
        ext = Path(photo.filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Unsupported image format. Use JPG, PNG, WEBP, or GIF.")
        content = await photo.read()
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail="Image size must be under 5 MB.")
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        fname = f"{secrets.token_hex(10)}{ext}"
        (UPLOAD_DIR / fname).write_bytes(content)
        image_path = f"/static/uploads/{fname}"

    prefix = "FB-L" if report_type == "lost" else "FB-F"
    ref_code = generate_code(prefix, 4)
    now = utc_now()

    initial_status = "open"
    custody = custody_location.strip()
    if report_type == "found":
        if not custody:
            custody = "Main Security Desk" if user["role"] == "admin" else "With Finder"
        if custody != "With Finder":
            initial_status = "in_custody"
    else:
        custody = ""

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO items
            (reference_code, report_type, title, description, category, campus_zone, location_detail,
             item_color, brand, date_occurred, status, custody_location, verification_question,
             image_path, reporter_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ref_code,
                report_type,
                title.strip(),
                description.strip(),
                category.strip() if category in CATEGORIES else "Other",
                campus_zone.strip() if campus_zone in CAMPUS_ZONES else campus_zone.strip(),
                location_detail.strip(),
                item_color.strip(),
                brand.strip(),
                date_occurred.strip(),
                initial_status,
                custody,
                verification_question.strip(),
                image_path,
                user["id"],
                now,
                now,
            ),
        )
        item_id = cur.lastrowid
        new_item = dict(conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone())
        matches = find_matches_for_item(conn, new_item, min_score=40, limit=5)

        # Notify reporters of top smart matches automatically!
        for m in matches[:2]:
            if m["match_score"] >= 50 and m["reporter_id"] != user["id"]:
                _create_notification(
                    conn,
                    m["reporter_id"],
                    f"Smart Match Found ({m['match_score']}%)",
                    f"New {report_type} report '{new_item['title']}' in {new_item['campus_zone']} closely matches your listing '{m['title']}'.",
                    f"/items/{item_id}",
                    "match",
                )
        if matches and matches[0]["match_score"] >= 50:
            _create_notification(
                conn,
                user["id"],
                f"We found {len(matches)} Smart Match{'es' if len(matches) > 1 else ''}!",
                f"Top match ({matches[0]['match_score']}%): {matches[0]['title']} at {matches[0]['campus_zone']}.",
                f"/items/{item_id}",
                "match",
            )

    return {
        "ok": True,
        "item": new_item,
        "matches": matches,
        "redirect": f"/items/{item_id}?created=1",
    }


@router.get("/items/{item_id}/matches")
def api_item_matches(item_id: int):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Item not found.")
        matches = find_matches_for_item(conn, dict(row), min_score=35, limit=6)
        return {"matches": matches}


class UpdateItemStatusPayload(BaseModel):
    status: Optional[str] = None
    custody_location: Optional[str] = None


@router.patch("/items/{item_id}/status")
def api_update_item_status(item_id: int, payload: UpdateItemStatusPayload, request: Request):
    user = require_user(request)
    with db_session() as conn:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not item:
            raise HTTPException(status_code=404, detail="Item not found.")
        if item["reporter_id"] != user["id"] and user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Only the reporter or Campus Admin can update this item.")

        new_status = payload.status or item["status"]
        if new_status not in ("open", "matched", "in_custody", "claim_pending", "recovered", "archived"):
            raise HTTPException(status_code=400, detail="Invalid status.")

        new_custody = payload.custody_location if payload.custody_location is not None else item["custody_location"]
        conn.execute(
            "UPDATE items SET status = ?, custody_location = ?, updated_at = ? WHERE id = ?",
            (new_status, new_custody, utc_now(), item_id),
        )
        return {"ok": True, "status": new_status, "custody_location": new_custody}


# ---------------------------------------------------------------------------
# Claims, Safe Messaging & Handover QR Verification
# ---------------------------------------------------------------------------

class CreateClaimPayload(BaseModel):
    proof_answer: str
    notes: str = ""
    matched_item_id: Optional[int] = None


@router.post("/items/{item_id}/claims")
def api_create_claim(item_id: int, payload: CreateClaimPayload, request: Request):
    user = require_user(request)
    if len(payload.proof_answer.strip()) < 4:
        raise HTTPException(status_code=400, detail="Please provide proof of ownership or identifying details.")

    with db_session() as conn:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not item:
            raise HTTPException(status_code=404, detail="Item not found.")
        if item["status"] == "recovered":
            raise HTTPException(status_code=400, detail="This item has already been recovered.")
        if item["reporter_id"] == user["id"]:
            raise HTTPException(status_code=400, detail="You cannot submit a claim on your own report.")

        existing = conn.execute(
            "SELECT id FROM claims WHERE item_id = ? AND claimant_id = ? AND status IN ('pending', 'approved')",
            (item_id, user["id"]),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="You already have an active claim on this item.")

        cur = conn.execute(
            """
            INSERT INTO claims (item_id, claimant_id, matched_item_id, proof_answer, notes, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                item_id,
                user["id"],
                payload.matched_item_id,
                payload.proof_answer.strip(),
                payload.notes.strip(),
                utc_now(),
            ),
        )
        claim_id = cur.lastrowid
        conn.execute(
            "UPDATE items SET status = 'claim_pending', updated_at = ? WHERE id = ? AND status IN ('open', 'matched', 'in_custody')",
            (utc_now(), item_id),
        )

        # Notify reporter
        action_word = "ownership claim" if item["report_type"] == "found" else "found-item match offer"
        _create_notification(
            conn,
            item["reporter_id"],
            f"New {action_word.title()} on {item['reference_code']}",
            f"{user['full_name']} submitted verification details for '{item['title']}'. Review and approve to generate a Handover QR.",
            f"/items/{item_id}",
            "claim",
        )

        # Also notify security desk if item is in custody
        if item["custody_location"] and item["custody_location"] != "With Finder":
            admins = conn.execute("SELECT id FROM users WHERE role = 'admin'").fetchall()
            for adm in admins:
                if adm["id"] != item["reporter_id"]:
                    _create_notification(
                        conn,
                        adm["id"],
                        f"Custody Claim Pending ({item['reference_code']})",
                        f"{user['full_name']} claimed '{item['title']}' stored at {item['custody_location']}.",
                        "/admin",
                        "claim",
                    )

    return {"ok": True, "claim_id": claim_id}


class ClaimDecisionPayload(BaseModel):
    decision: str  # approve | reject


@router.post("/claims/{claim_id}/decision")
def api_claim_decision(claim_id: int, payload: ClaimDecisionPayload, request: Request):
    user = require_user(request)
    if payload.decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="Decision must be 'approve' or 'reject'.")

    with db_session() as conn:
        claim = conn.execute(
            """
            SELECT c.*, i.reporter_id, i.title AS item_title, i.reference_code, i.custody_location
            FROM claims c
            JOIN items i ON i.id = c.item_id
            WHERE c.id = ?
            """,
            (claim_id,),
        ).fetchone()
        if not claim:
            raise HTTPException(status_code=404, detail="Claim not found.")
        if claim["reporter_id"] != user["id"] and user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Only the item reporter or Campus Security Desk can review claims.")
        if claim["status"] not in ("pending",):
            raise HTTPException(status_code=400, detail="This claim has already been processed.")

        if payload.decision == "approve":
            handover_code = generate_code("FB-HND", 6)
            handover_pin = generate_pin(6)
            conn.execute(
                """
                UPDATE claims
                SET status = 'approved', handover_code = ?, handover_pin = ?
                WHERE id = ?
                """,
                (handover_code, handover_pin, claim_id),
            )
            conn.execute(
                "UPDATE items SET status = 'claim_pending', updated_at = ? WHERE id = ?",
                (utc_now(), claim["item_id"]),
            )
            _create_notification(
                conn,
                claim["claimant_id"],
                "Claim Approved — Handover QR Ready!",
                f"Your claim for '{claim['item_title']}' was approved! Show QR code {handover_code} (PIN: {handover_pin}) at handover.",
                f"/items/{claim['item_id']}",
                "qr",
            )
            return {
                "ok": True,
                "status": "approved",
                "handover_code": handover_code,
                "handover_pin": handover_pin,
            }
        else:
            conn.execute("UPDATE claims SET status = 'rejected' WHERE id = ?", (claim_id,))
            # Revert item status if no other active claims
            other = conn.execute(
                "SELECT COUNT(*) AS cnt FROM claims WHERE item_id = ? AND status IN ('pending', 'approved')",
                (claim["item_id"],),
            ).fetchone()["cnt"]
            if other == 0:
                reverted = "in_custody" if (claim["custody_location"] and claim["custody_location"] != "With Finder") else "open"
                conn.execute("UPDATE items SET status = ?, updated_at = ? WHERE id = ?", (reverted, utc_now(), claim["item_id"]))
            _create_notification(
                conn,
                claim["claimant_id"],
                "Claim Update",
                f"Your claim for '{claim['item_title']}' could not be verified. Contact the Campus Security Desk if you need help.",
                f"/items/{claim['item_id']}",
                "info",
            )
            return {"ok": True, "status": "rejected"}


class MessagePayload(BaseModel):
    body: str


@router.post("/claims/{claim_id}/messages")
def api_send_message(claim_id: int, payload: MessagePayload, request: Request):
    user = require_user(request)
    body = payload.body.strip()
    if not body:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    with db_session() as conn:
        claim = conn.execute(
            """
            SELECT c.*, i.reporter_id, i.title AS item_title
            FROM claims c
            JOIN items i ON i.id = c.item_id
            WHERE c.id = ?
            """,
            (claim_id,),
        ).fetchone()
        if not claim:
            raise HTTPException(status_code=404, detail="Claim thread not found.")

        allowed_users = {claim["claimant_id"], claim["reporter_id"]}
        if user["id"] not in allowed_users and user["role"] != "admin":
            raise HTTPException(status_code=403, detail="You do not have access to this conversation.")

        now = utc_now()
        conn.execute(
            "INSERT INTO messages (item_id, claim_id, sender_id, body, created_at) VALUES (?, ?, ?, ?, ?)",
            (claim["item_id"], claim_id, user["id"], body, now),
        )

        # Notify the other party
        recipient_id = claim["reporter_id"] if user["id"] == claim["claimant_id"] else claim["claimant_id"]
        if recipient_id != user["id"]:
            _create_notification(
                conn,
                recipient_id,
                f"New Message on '{claim['item_title']}'",
                f"{user['full_name']}: {body[:90]}",
                f"/items/{claim['item_id']}",
                "message",
            )

        return {
            "ok": True,
            "message": {
                "sender_name": user["full_name"],
                "sender_role": user["role"],
                "body": body,
                "created_at": now,
            },
        }


class VerifyHandoverPayload(BaseModel):
    handover_code: str
    pin: str = ""


@router.post("/handover/verify")
def api_verify_handover(payload: VerifyHandoverPayload, request: Request):
    user = require_user(request)
    code = payload.handover_code.strip().upper()
    pin = payload.pin.strip()

    with db_session() as conn:
        claim = conn.execute(
            """
            SELECT c.*, i.reporter_id, i.title AS item_title, i.reference_code, i.linked_tag_id,
                   u.full_name AS claimant_name
            FROM claims c
            JOIN items i ON i.id = c.item_id
            JOIN users u ON u.id = c.claimant_id
            WHERE UPPER(c.handover_code) = ?
            """,
            (code,),
        ).fetchone()
        if not claim:
            raise HTTPException(status_code=404, detail="Invalid Handover QR code.")
        if claim["status"] == "completed":
            raise HTTPException(status_code=400, detail="This handover has already been verified and completed.")
        if claim["status"] != "approved":
            raise HTTPException(status_code=400, detail="This claim is not approved for handover.")

        # Only the item reporter, Campus Security Admin, or (if PIN matches) participating user can finalize
        if user["role"] != "admin" and user["id"] != claim["reporter_id"]:
            raise HTTPException(
                status_code=403,
                detail="Only the Finder/Reporter or Campus Security Desk can scan and confirm handover.",
            )

        if pin and pin != claim["handover_pin"]:
            raise HTTPException(status_code=400, detail="Incorrect 6-digit Handover PIN.")

        now = utc_now()
        conn.execute(
            "UPDATE claims SET status = 'completed', verified_by = ?, verified_at = ? WHERE id = ?",
            (user["id"], now, claim["id"]),
        )
        conn.execute(
            "UPDATE items SET status = 'recovered', updated_at = ? WHERE id = ?",
            (now, claim["item_id"]),
        )
        if claim["matched_item_id"]:
            conn.execute(
                "UPDATE items SET status = 'recovered', updated_at = ? WHERE id = ?",
                (now, claim["matched_item_id"]),
            )
        if claim["linked_tag_id"]:
            conn.execute(
                "UPDATE asset_tags SET is_lost = 0 WHERE id = ?",
                (claim["linked_tag_id"],),
            )

        _create_notification(
            conn,
            claim["claimant_id"],
            "Item Recovery Completed!",
            f"Handover for '{claim['item_title']}' ({claim['reference_code']}) was verified via QR by {user['full_name']}.",
            f"/items/{claim['item_id']}",
            "success",
        )
        if claim["reporter_id"] != user["id"]:
            _create_notification(
                conn,
                claim["reporter_id"],
                "Handover Confirmed",
                f"'{claim['item_title']}' was safely returned to {claim['claimant_name']}.",
                f"/items/{claim['item_id']}",
                "success",
            )

    return {
        "ok": True,
        "item_id": claim["item_id"],
        "item_title": claim["item_title"],
        "claimant_name": claim["claimant_name"],
        "verified_at": now,
    }


# ---------------------------------------------------------------------------
# Personal Asset QR Tags
# ---------------------------------------------------------------------------

class CreateTagPayload(BaseModel):
    asset_name: str
    category: str
    brand: str = ""
    color: str = ""
    public_note: str = ""
    preferred_dropoff: str = "Main Security Desk"


class UpdateTagPayload(BaseModel):
    is_lost: Optional[bool] = None
    public_note: Optional[str] = None
    preferred_dropoff: Optional[str] = None


class TagFoundAlertPayload(BaseModel):
    finder_name: str
    finder_contact: str = ""
    found_zone: str
    dropoff_status: str = "With Finder"
    message: str
    create_found_report: bool = True


@router.get("/tags")
def api_list_my_tags(request: Request):
    user = require_user(request)
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM asset_tags WHERE owner_id = ? ORDER BY created_at DESC",
            (user["id"],),
        ).fetchall()
        return {"tags": [dict(r) for r in rows]}


@router.post("/tags")
def api_create_tag(payload: CreateTagPayload, request: Request):
    user = require_user(request)
    if len(payload.asset_name.strip()) < 2:
        raise HTTPException(status_code=400, detail="Please enter a name for your belonging.")

    tag_code = generate_code("FB-TAG", 6)
    now = utc_now()
    note = payload.public_note.strip() or f"Belongs to a {user['role']} on campus. Please leave at {payload.preferred_dropoff} or send an alert here."

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO asset_tags
            (tag_code, owner_id, asset_name, category, brand, color, public_note, preferred_dropoff, is_lost, scan_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?)
            """,
            (
                tag_code,
                user["id"],
                payload.asset_name.strip(),
                payload.category if payload.category in CATEGORIES else "Other",
                payload.brand.strip(),
                payload.color.strip(),
                note,
                payload.preferred_dropoff if payload.preferred_dropoff in CUSTODY_LOCATIONS else "Main Security Desk",
                now,
            ),
        )
        tag = dict(conn.execute("SELECT * FROM asset_tags WHERE id = ?", (cur.lastrowid,)).fetchone())
    return {"ok": True, "tag": tag}


@router.patch("/tags/{tag_id}")
def api_update_tag(tag_id: int, payload: UpdateTagPayload, request: Request):
    user = require_user(request)
    with db_session() as conn:
        tag = conn.execute("SELECT * FROM asset_tags WHERE id = ?", (tag_id,)).fetchone()
        if not tag:
            raise HTTPException(status_code=404, detail="Asset tag not found.")
        if tag["owner_id"] != user["id"] and user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Not authorized to modify this tag.")

        is_lost = int(payload.is_lost) if payload.is_lost is not None else tag["is_lost"]
        public_note = payload.public_note.strip() if payload.public_note is not None else tag["public_note"]
        preferred_dropoff = payload.preferred_dropoff if payload.preferred_dropoff is not None else tag["preferred_dropoff"]

        conn.execute(
            "UPDATE asset_tags SET is_lost = ?, public_note = ?, preferred_dropoff = ? WHERE id = ?",
            (is_lost, public_note, preferred_dropoff, tag_id),
        )
        return {"ok": True, "is_lost": bool(is_lost)}


@router.delete("/tags/{tag_id}")
def api_delete_tag(tag_id: int, request: Request):
    user = require_user(request)
    with db_session() as conn:
        tag = conn.execute("SELECT * FROM asset_tags WHERE id = ?", (tag_id,)).fetchone()
        if not tag:
            raise HTTPException(status_code=404, detail="Asset tag not found.")
        if tag["owner_id"] != user["id"] and user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Not authorized.")
        conn.execute("DELETE FROM asset_tags WHERE id = ?", (tag_id,))
    return {"ok": True}


@router.post("/tags/{tag_code}/found-alert")
def api_tag_found_alert(tag_code: str, payload: TagFoundAlertPayload, request: Request):
    """Public endpoint triggered when someone scans a personal Asset QR sticker."""
    code = tag_code.strip().upper()
    if len(payload.finder_name.strip()) < 2 or len(payload.message.strip()) < 4:
        raise HTTPException(status_code=400, detail="Please enter your name and a brief message for the owner.")

    current_user = get_current_user(request)
    now = utc_now()

    with db_session() as conn:
        tag = conn.execute("SELECT * FROM asset_tags WHERE UPPER(tag_code) = ?", (code,)).fetchone()
        if not tag:
            raise HTTPException(status_code=404, detail="QR Asset Tag not recognized.")

        linked_item_id = None
        if payload.create_found_report:
            # Attribute found report to logged-in finder or fallback to campus security desk account
            reporter_id = current_user["id"] if current_user else None
            if reporter_id is None:
                adm = conn.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1").fetchone()
                reporter_id = adm["id"] if adm else tag["owner_id"]

            ref_code = generate_code("FB-F", 4)
            item_status = "in_custody" if payload.dropoff_status != "With Finder" else "open"
            cur_item = conn.execute(
                """
                INSERT INTO items
                (reference_code, report_type, title, description, category, campus_zone, location_detail,
                 item_color, brand, date_occurred, status, custody_location, verification_question,
                 image_path, reporter_id, linked_tag_id, created_at, updated_at)
                VALUES (?, 'found', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)
                """,
                (
                    ref_code,
                    f"{tag['asset_name']} (QR Tag {tag['tag_code']})",
                    f"Reported via QR Tag scan by {payload.finder_name.strip()}: {payload.message.strip()}",
                    tag["category"],
                    payload.found_zone,
                    f"QR scan report — {payload.dropoff_status}",
                    tag["color"],
                    tag["brand"],
                    now[:10],
                    item_status,
                    payload.dropoff_status,
                    f"Verify ownership of registered tag {tag['tag_code']}",
                    reporter_id,
                    tag["id"],
                    now,
                    now,
                ),
            )
            linked_item_id = cur_item.lastrowid

            # Pre-generate an approved handover claim for the registered tag owner so pickup is instant!
            handover_code = generate_code("FB-HND", 6)
            handover_pin = generate_pin(6)
            conn.execute(
                """
                INSERT INTO claims
                (item_id, claimant_id, proof_answer, notes, status, handover_code, handover_pin, created_at)
                VALUES (?, ?, ?, ?, 'approved', ?, ?, ?)
                """,
                (
                    linked_item_id,
                    tag["owner_id"],
                    f"Verified registered owner of QR Asset Tag {tag['tag_code']}.",
                    f"Finder note: {payload.message.strip()}",
                    handover_code,
                    handover_pin,
                    now,
                ),
            )
            conn.execute("UPDATE items SET status = 'claim_pending' WHERE id = ?", (linked_item_id,))

        conn.execute(
            """
            INSERT INTO tag_scans
            (tag_id, finder_name, finder_contact, found_zone, message, dropoff_status, linked_item_id, is_read, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                tag["id"],
                payload.finder_name.strip(),
                payload.finder_contact.strip(),
                payload.found_zone,
                payload.message.strip(),
                payload.dropoff_status,
                linked_item_id,
                now,
            ),
        )
        conn.execute("UPDATE asset_tags SET scan_count = scan_count + 1, is_lost = 1 WHERE id = ?", (tag["id"],))

        link = f"/items/{linked_item_id}" if linked_item_id else "/my-assets"
        _create_notification(
            conn,
            tag["owner_id"],
            f"QR Tag Scanned: {tag['asset_name']}!",
            f"{payload.finder_name.strip()} found it at {payload.found_zone} ({payload.dropoff_status}). Handover QR is ready!",
            link,
            "qr",
        )

    return {
        "ok": True,
        "linked_item_id": linked_item_id,
        "message": "Owner has been notified safely without exposing their personal contact details!",
    }


# ---------------------------------------------------------------------------
# Notifications & Admin Helpers
# ---------------------------------------------------------------------------

@router.post("/notifications/read-all")
def api_mark_notifications_read(request: Request):
    user = require_user(request)
    with db_session() as conn:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user["id"],))
    return {"ok": True}


@router.get("/lookup/{code}")
def api_lookup_code(code: str):
    """Resolve any FindBack QR code (Tag, Handover, or Item Reference) to its target URL."""
    clean = code.strip().upper()
    # Allow full URLs scanned from QR codes
    if "/T/" in clean:
        clean = clean.split("/T/", 1)[1].split("?")[0].strip("/")
    elif "/VERIFY/" in clean:
        clean = clean.split("/VERIFY/", 1)[1].split("?")[0].strip("/")
    elif "/ITEMS/" in clean:
        item_part = clean.split("/ITEMS/", 1)[1].split("?")[0].strip("/")
        if item_part.isdigit():
            return {"ok": True, "kind": "item", "redirect": f"/items/{item_part}"}

    with db_session() as conn:
        tag = conn.execute("SELECT tag_code FROM asset_tags WHERE UPPER(tag_code) = ?", (clean,)).fetchone()
        if tag:
            return {"ok": True, "kind": "tag", "redirect": f"/t/{tag['tag_code']}"}

        claim = conn.execute("SELECT handover_code FROM claims WHERE UPPER(handover_code) = ?", (clean,)).fetchone()
        if claim:
            return {"ok": True, "kind": "handover", "redirect": f"/verify/{claim['handover_code']}"}

        item = conn.execute("SELECT id FROM items WHERE UPPER(reference_code) = ?", (clean,)).fetchone()
        if item:
            return {"ok": True, "kind": "item", "redirect": f"/items/{item['id']}"}

    raise HTTPException(status_code=404, detail=f"No FindBack record matched code '{code}'.")


# ---------------------------------------------------------------------------
# Dynamic QR Code PNG Endpoints
# ---------------------------------------------------------------------------

@router.get("/qr/tag/{tag_code}.png")
def api_qr_tag(tag_code: str, request: Request):
    url = f"{_base_url(request)}/t/{tag_code.upper()}"
    png = make_qr_png(url, box_size=8, border=2, fill_color="#0F172A")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "public, max-age=300"})


@router.get("/qr/item/{item_id}.png")
def api_qr_item(item_id: int, request: Request):
    url = f"{_base_url(request)}/items/{item_id}"
    png = make_qr_png(url, box_size=8, border=2, fill_color="#1E3A8A")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "public, max-age=300"})


@router.get("/qr/handover/{handover_code}.png")
def api_qr_handover(handover_code: str, request: Request):
    url = f"{_base_url(request)}/verify/{handover_code.upper()}"
    png = make_qr_png(url, box_size=9, border=2, fill_color="#0F766E")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "public, max-age=300"})


@router.get("/qr/poster.png")
def api_qr_poster(request: Request, zone: str = "Central Library", report_type: str = "found"):
    rtype = "lost" if report_type == "lost" else "found"
    url = f"{_base_url(request)}/report?type={rtype}&zone={quote_plus(zone)}"
    png = make_qr_png(url, box_size=12, border=3, fill_color="#0F172A")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "public, max-age=300"})


@router.get("/health")
def api_health():
    return JSONResponse({"status": "ok", "service": "FindBack"})
