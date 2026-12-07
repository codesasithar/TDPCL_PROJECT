"""Server-rendered HTML pages for FindBack."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import get_current_user
from app.constants import CAMPUS_ZONES, CATEGORIES, CUSTODY_LOCATIONS, STATUS_LABELS
from app.database import db_session
from app.matching import find_matches_for_item

router = APIRouter(tags=["pages"])
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _ctx(request: Request, **extra):
    user = get_current_user(request)
    base = {
        "request": request,
        "user": user,
        "categories": CATEGORIES,
        "campus_zones": CAMPUS_ZONES,
        "custody_locations": CUSTODY_LOCATIONS,
        "status_labels": STATUS_LABELS,
        "today": date.today().isoformat(),
    }
    base.update(extra)
    return base


@router.get("/", response_class=HTMLResponse)
def page_home(request: Request):
    with db_session() as conn:
        stats = {
            "total_reports": conn.execute("SELECT COUNT(*) AS c FROM items WHERE status != 'archived'").fetchone()["c"],
            "open_lost": conn.execute("SELECT COUNT(*) AS c FROM items WHERE report_type = 'lost' AND status != 'recovered' AND status != 'archived'").fetchone()["c"],
            "open_found": conn.execute("SELECT COUNT(*) AS c FROM items WHERE report_type = 'found' AND status != 'recovered' AND status != 'archived'").fetchone()["c"],
            "recovered": conn.execute("SELECT COUNT(*) AS c FROM items WHERE status = 'recovered'").fetchone()["c"],
            "qr_tags": conn.execute("SELECT COUNT(*) AS c FROM asset_tags").fetchone()["c"],
        }
        recent_items = [
            dict(r)
            for r in conn.execute(
                """
                SELECT i.*, u.full_name AS reporter_name, u.role AS reporter_role
                FROM items i
                JOIN users u ON u.id = i.reporter_id
                WHERE i.status != 'archived'
                ORDER BY CASE WHEN i.status = 'recovered' THEN 1 ELSE 0 END, i.created_at DESC
                LIMIT 6
                """
            ).fetchall()
        ]

        # Build live smart-match showcase pairs for the homepage
        lost_items = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM items WHERE report_type = 'lost' AND status IN ('open', 'matched', 'claim_pending') ORDER BY created_at DESC LIMIT 6"
            ).fetchall()
        ]
        smart_pairs = []
        for l_item in lost_items:
            matches = find_matches_for_item(conn, l_item, min_score=55, limit=1)
            if matches:
                smart_pairs.append({"lost": l_item, "found": matches[0], "score": matches[0]["match_score"], "reasons": matches[0]["match_reasons"]})
        smart_pairs.sort(key=lambda x: x["score"], reverse=True)

    return templates.TemplateResponse(
        request,
        "index.html",
        _ctx(request, active_nav="home", stats=stats, recent_items=recent_items, smart_pairs=smart_pairs[:2]),
    )


@router.get("/browse", response_class=HTMLResponse)
def page_browse(
    request: Request,
    type: str = "",
    category: str = "",
    zone: str = "",
    status: str = "",
    q: str = "",
):
    clauses = ["i.status != 'archived'"]
    params: list = []

    if type in ("lost", "found"):
        clauses.append("i.report_type = ?")
        params.append(type)
    if category:
        clauses.append("i.category = ?")
        params.append(category)
    if zone:
        clauses.append("i.campus_zone = ?")
        params.append(zone)
    if status:
        clauses.append("i.status = ?")
        params.append(status)
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(i.title LIKE ? OR i.description LIKE ? OR i.brand LIKE ? OR i.item_color LIKE ? OR i.campus_zone LIKE ? OR i.reference_code LIKE ?)"
        )
        params.extend([like] * 6)

    with db_session() as conn:
        items = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT i.*, u.full_name AS reporter_name, u.role AS reporter_role
                FROM items i
                JOIN users u ON u.id = i.reporter_id
                WHERE {' AND '.join(clauses)}
                ORDER BY CASE WHEN i.status = 'recovered' THEN 1 ELSE 0 END, i.created_at DESC
                """,
                params,
            ).fetchall()
        ]

    return templates.TemplateResponse(
        request,
        "browse.html",
        _ctx(
            request,
            active_nav="browse",
            items=items,
            filters={"type": type, "category": category, "zone": zone, "status": status, "q": q},
        ),
    )


@router.get("/report", response_class=HTMLResponse)
def page_report(request: Request, type: str = "lost", zone: str = ""):
    report_type = "found" if type == "found" else "lost"
    return templates.TemplateResponse(
        request,
        "report.html",
        _ctx(request, active_nav="report", initial_type=report_type, initial_zone=zone),
    )


@router.get("/items/{item_id}", response_class=HTMLResponse)
def page_item_detail(request: Request, item_id: int, created: Optional[int] = None):
    user = get_current_user(request)
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT i.*, u.full_name AS reporter_name, u.role AS reporter_role,
                   u.department AS reporter_dept, u.email AS reporter_email,
                   t.tag_code AS linked_tag_code
            FROM items i
            JOIN users u ON u.id = i.reporter_id
            LEFT JOIN asset_tags t ON t.id = i.linked_tag_id
            WHERE i.id = ?
            """,
            (item_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Item not found.")

        item = dict(row)
        matches = find_matches_for_item(conn, item, min_score=38, limit=4)

        # Fetch claims visible to current user (reporter/admin sees all; claimant sees their own)
        raw_claims = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.*, u.full_name AS claimant_name, u.role AS claimant_role,
                       u.department AS claimant_dept, v.full_name AS verifier_name
                FROM claims c
                JOIN users u ON u.id = c.claimant_id
                LEFT JOIN users v ON v.id = c.verified_by
                WHERE c.item_id = ?
                ORDER BY c.created_at DESC
                """,
                (item_id,),
            ).fetchall()
        ]

        visible_claims = []
        user_has_claim = False
        for c in raw_claims:
            if user and c["claimant_id"] == user["id"]:
                user_has_claim = True
            can_see = user and (
                user["role"] == "admin"
                or user["id"] == item["reporter_id"]
                or user["id"] == c["claimant_id"]
            )
            if can_see:
                msgs = [
                    dict(m)
                    for m in conn.execute(
                        """
                        SELECT m.*, u.full_name AS sender_name, u.role AS sender_role
                        FROM messages m
                        JOIN users u ON u.id = m.sender_id
                        WHERE m.claim_id = ?
                        ORDER BY m.created_at ASC
                        """,
                        (c["id"],),
                    ).fetchall()
                ]
                c["messages"] = msgs
                visible_claims.append(c)

        # Opposite-type open items authored by current user (so they can link when claiming)
        my_opposite_items = []
        if user:
            opp = "lost" if item["report_type"] == "found" else "found"
            my_opposite_items = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, reference_code, title FROM items WHERE reporter_id = ? AND report_type = ? AND status != 'recovered'",
                    (user["id"], opp),
                ).fetchall()
            ]

    return templates.TemplateResponse(
        request,
        "item_detail.html",
        _ctx(
            request,
            active_nav="browse",
            item=item,
            matches=matches,
            visible_claims=visible_claims,
            total_claims_count=len(raw_claims),
            user_has_claim=user_has_claim,
            my_opposite_items=my_opposite_items,
            just_created=bool(created),
        ),
    )


@router.get("/my-assets", response_class=HTMLResponse)
def page_my_assets(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login?next=/my-assets", status_code=302)

    with db_session() as conn:
        tags = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM asset_tags WHERE owner_id = ? ORDER BY created_at DESC",
                (user["id"],),
            ).fetchall()
        ]
        scans = [
            dict(r)
            for r in conn.execute(
                """
                SELECT s.*, t.asset_name, t.tag_code
                FROM tag_scans s
                JOIN asset_tags t ON t.id = s.tag_id
                WHERE t.owner_id = ?
                ORDER BY s.created_at DESC
                """,
                (user["id"],),
            ).fetchall()
        ]

    return templates.TemplateResponse(
        request,
        "my_assets.html",
        _ctx(request, active_nav="assets", tags=tags, scans=scans),
    )


@router.get("/t/{tag_code}", response_class=HTMLResponse)
def page_tag_scan(request: Request, tag_code: str):
    """Public privacy-safe landing page when someone scans a personal Asset QR sticker."""
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT t.id, t.tag_code, t.asset_name, t.category, t.brand, t.color,
                   t.public_note, t.preferred_dropoff, t.is_lost, t.scan_count,
                   u.role AS owner_role, u.department AS owner_dept
            FROM asset_tags t
            JOIN users u ON u.id = t.owner_id
            WHERE UPPER(t.tag_code) = ?
            """,
            (tag_code.strip().upper(),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="QR Asset Tag not found.")
        tag = dict(row)

    return templates.TemplateResponse(
        request,
        "tag_scan.html",
        _ctx(request, active_nav="qr", tag=tag),
    )


@router.get("/qr-hub", response_class=HTMLResponse)
def page_qr_hub(request: Request, zone: str = "Central Library", report_type: str = "found"):
    selected_zone = zone if zone in CAMPUS_ZONES else CAMPUS_ZONES[0]
    selected_type = "lost" if report_type == "lost" else "found"
    with db_session() as conn:
        sample_tags = [
            dict(r)
            for r in conn.execute("SELECT tag_code, asset_name FROM asset_tags ORDER BY id ASC LIMIT 3").fetchall()
        ]
        sample_handovers = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.handover_code, i.title
                FROM claims c
                JOIN items i ON i.id = c.item_id
                WHERE c.status = 'approved' AND c.handover_code IS NOT NULL
                LIMIT 2
                """
            ).fetchall()
        ]
    return templates.TemplateResponse(
        request,
        "qr_hub.html",
        _ctx(
            request,
            active_nav="qr",
            selected_zone=selected_zone,
            selected_type=selected_type,
            sample_tags=sample_tags,
            sample_handovers=sample_handovers,
        ),
    )


@router.get("/verify/{handover_code}", response_class=HTMLResponse)
def page_verify_handover(request: Request, handover_code: str):
    user = get_current_user(request)
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT c.*, i.reference_code, i.title AS item_title, i.category, i.campus_zone,
                   i.custody_location, i.status AS item_status, i.reporter_id,
                   u.full_name AS claimant_name, u.department AS claimant_dept, u.campus_id AS claimant_campus_id,
                   r.full_name AS reporter_name, v.full_name AS verifier_name
            FROM claims c
            JOIN items i ON i.id = c.item_id
            JOIN users u ON u.id = c.claimant_id
            JOIN users r ON r.id = i.reporter_id
            LEFT JOIN users v ON v.id = c.verified_by
            WHERE UPPER(c.handover_code) = ?
            """,
            (handover_code.strip().upper(),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Handover QR code not found.")
        claim = dict(row)

    can_verify = bool(user and (user["role"] == "admin" or user["id"] == claim["reporter_id"]))
    return templates.TemplateResponse(
        request,
        "verify_handover.html",
        _ctx(request, active_nav="qr", claim=claim, can_verify=can_verify),
    )


@router.get("/dashboard", response_class=HTMLResponse)
def page_dashboard(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login?next=/dashboard", status_code=302)

    with db_session() as conn:
        my_items = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM items WHERE reporter_id = ? ORDER BY created_at DESC",
                (user["id"],),
            ).fetchall()
        ]
        # Attach best smart match to each open item
        for item in my_items:
            if item["status"] in ("open", "matched", "in_custody", "claim_pending"):
                m = find_matches_for_item(conn, item, min_score=45, limit=2)
                item["top_matches"] = m
            else:
                item["top_matches"] = []

        my_claims = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.*, i.title AS item_title, i.reference_code, i.campus_zone, i.custody_location, i.report_type
                FROM claims c
                JOIN items i ON i.id = c.item_id
                WHERE c.claimant_id = ?
                ORDER BY c.created_at DESC
                """,
                (user["id"],),
            ).fetchall()
        ]

        incoming_claims = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.*, i.title AS item_title, i.reference_code, u.full_name AS claimant_name
                FROM claims c
                JOIN items i ON i.id = c.item_id
                JOIN users u ON u.id = c.claimant_id
                WHERE i.reporter_id = ? AND c.status IN ('pending', 'approved')
                ORDER BY c.created_at DESC
                """,
                (user["id"],),
            ).fetchall()
        ]

        notifications = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 12",
                (user["id"],),
            ).fetchall()
        ]

        my_tags_count = conn.execute(
            "SELECT COUNT(*) AS c FROM asset_tags WHERE owner_id = ?",
            (user["id"],),
        ).fetchone()["c"]

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        _ctx(
            request,
            active_nav="dashboard",
            my_items=my_items,
            my_claims=my_claims,
            incoming_claims=incoming_claims,
            notifications=notifications,
            my_tags_count=my_tags_count,
        ),
    )


@router.get("/admin", response_class=HTMLResponse)
def page_admin(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login?next=/admin", status_code=302)
    if user["role"] != "admin":
        return RedirectResponse(url="/dashboard", status_code=302)

    with db_session() as conn:
        metrics = {
            "total_items": conn.execute("SELECT COUNT(*) AS c FROM items").fetchone()["c"],
            "in_custody": conn.execute("SELECT COUNT(*) AS c FROM items WHERE custody_location != '' AND custody_location != 'With Finder' AND status != 'recovered'").fetchone()["c"],
            "pending_claims": conn.execute("SELECT COUNT(*) AS c FROM claims WHERE status = 'pending'").fetchone()["c"],
            "approved_handovers": conn.execute("SELECT COUNT(*) AS c FROM claims WHERE status = 'approved'").fetchone()["c"],
            "recovered": conn.execute("SELECT COUNT(*) AS c FROM items WHERE status = 'recovered'").fetchone()["c"],
            "registered_tags": conn.execute("SELECT COUNT(*) AS c FROM asset_tags").fetchone()["c"],
        }

        claims_queue = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.*, i.reference_code, i.title AS item_title, i.custody_location, i.campus_zone,
                       u.full_name AS claimant_name, u.campus_id AS claimant_campus_id, u.department AS claimant_dept
                FROM claims c
                JOIN items i ON i.id = c.item_id
                JOIN users u ON u.id = c.claimant_id
                WHERE c.status IN ('pending', 'approved')
                ORDER BY CASE WHEN c.status = 'pending' THEN 0 ELSE 1 END, c.created_at DESC
                """
            ).fetchall()
        ]

        all_items = [
            dict(r)
            for r in conn.execute(
                """
                SELECT i.*, u.full_name AS reporter_name, u.role AS reporter_role
                FROM items i
                JOIN users u ON u.id = i.reporter_id
                ORDER BY i.created_at DESC
                LIMIT 30
                """
            ).fetchall()
        ]

        # High-confidence unmatched pairs for admin to review
        open_lost = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM items WHERE report_type = 'lost' AND status IN ('open', 'matched') ORDER BY created_at DESC"
            ).fetchall()
        ]
        admin_matches = []
        for l_item in open_lost:
            m = find_matches_for_item(conn, l_item, min_score=50, limit=1)
            if m:
                admin_matches.append({"lost": l_item, "found": m[0], "score": m[0]["match_score"], "reasons": m[0]["match_reasons"]})
        admin_matches.sort(key=lambda x: x["score"], reverse=True)

    return templates.TemplateResponse(
        request,
        "admin.html",
        _ctx(
            request,
            active_nav="admin",
            metrics=metrics,
            claims_queue=claims_queue,
            all_items=all_items,
            admin_matches=admin_matches,
        ),
    )


@router.get("/login", response_class=HTMLResponse)
def page_login(request: Request, next: str = "/dashboard"):
    if get_current_user(request):
        return RedirectResponse(url=next, status_code=302)
    return templates.TemplateResponse(
        request,
        "auth.html",
        _ctx(request, active_nav="auth", mode="login", next_url=next),
    )


@router.get("/register", response_class=HTMLResponse)
def page_register(request: Request, next: str = "/dashboard"):
    if get_current_user(request):
        return RedirectResponse(url=next, status_code=302)
    return templates.TemplateResponse(
        request,
        "auth.html",
        _ctx(request, active_nav="auth", mode="register", next_url=next),
    )
