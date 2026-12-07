"""Smart Lost & Found auto-matching engine.

Computes explainable similarity scores between opposite-type reports (lost <-> found)
using category alignment, campus zone proximity, brand/color overlap, normalized
keyword similarity (exact + fuzzy), and temporal proximity.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any

from app.constants import ZONE_CLUSTERS

STOPWORDS = {
    "a", "an", "the", "in", "on", "at", "to", "for", "of", "with", "near", "by",
    "from", "and", "or", "is", "was", "my", "i", "it", "this", "that", "lost",
    "found", "item", "campus", "please", "help", "left", "around", "inside",
    "outside", "table", "desk", "floor", "room", "building", "block", "very",
    "small", "big", "has", "have", "some", "someone", "anyone", "there",
}

ACTIVE_STATUSES = ("open", "matched", "in_custody", "claim_pending")


def _tokenize(text: str) -> set[str]:
    if not text:
        return set()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    tokens = {tok for tok in cleaned.split() if len(tok) >= 2 and tok not in STOPWORDS}
    return tokens


def _parse_date(date_str: str) -> datetime | None:
    if not date_str:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(date_str[:10], fmt[:8] if fmt == "%Y-%m-%d" else fmt)
        except ValueError:
            continue
    return None


def _fuzzy_token_matches(tokens_a: set[str], tokens_b: set[str]) -> list[str]:
    matched: list[str] = []
    exact = tokens_a & tokens_b
    matched.extend(sorted(exact))
    rem_a = tokens_a - exact
    rem_b = tokens_b - exact
    for ta in sorted(rem_a):
        if len(ta) < 4:
            continue
        for tb in sorted(rem_b):
            if len(tb) < 4:
                continue
            if ta in tb or tb in ta or SequenceMatcher(None, ta, tb).ratio() >= 0.82:
                matched.append(ta)
                break
    return matched


def compute_match(source: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Return {'score': int (0-99), 'reasons': list[str]} comparing two opposite-type items."""
    if source.get("report_type") == candidate.get("report_type"):
        return {"score": 0, "reasons": []}

    score = 0.0
    reasons: list[str] = []

    # 1. Category alignment (up to 28 pts)
    src_cat = (source.get("category") or "").strip().lower()
    cand_cat = (candidate.get("category") or "").strip().lower()
    if src_cat and src_cat == cand_cat:
        score += 28.0
        reasons.append(f"Same category: {candidate.get('category')}")

    # 2. Campus zone & cluster proximity (up to 22 pts)
    src_zone = (source.get("campus_zone") or "").strip()
    cand_zone = (candidate.get("campus_zone") or "").strip()
    if src_zone and cand_zone:
        if src_zone.lower() == cand_zone.lower():
            score += 22.0
            reasons.append(f"Same campus zone: {cand_zone}")
        elif ZONE_CLUSTERS.get(src_zone) and ZONE_CLUSTERS.get(src_zone) == ZONE_CLUSTERS.get(cand_zone):
            score += 11.0
            reasons.append(f"Nearby campus area ({cand_zone})")

    # 3. Title & description keyword overlap (up to 32 pts)
    src_title_toks = _tokenize(source.get("title", ""))
    cand_title_toks = _tokenize(candidate.get("title", ""))
    src_all_toks = src_title_toks | _tokenize(source.get("description", "")) | _tokenize(source.get("location_detail", ""))
    cand_all_toks = cand_title_toks | _tokenize(candidate.get("description", "")) | _tokenize(candidate.get("location_detail", ""))

    title_hits = _fuzzy_token_matches(src_title_toks, cand_title_toks)
    all_hits = _fuzzy_token_matches(src_all_toks, cand_all_toks)

    if title_hits:
        title_ratio = len(title_hits) / max(1, min(len(src_title_toks), len(cand_title_toks)))
        score += min(20.0, 8.0 + title_ratio * 12.0)

    if all_hits:
        denom = max(1, min(len(src_all_toks), len(cand_all_toks)))
        kw_ratio = len(all_hits) / denom
        score += min(14.0, kw_ratio * 18.0)
        preview = ", ".join(all_hits[:4])
        reasons.append(f"Matched keywords: {preview}")

    # 4. Brand & Color match (up to 12 pts)
    src_brand = (source.get("brand") or "").strip().lower()
    cand_brand = (candidate.get("brand") or "").strip().lower()
    if src_brand and cand_brand and (src_brand == cand_brand or src_brand in cand_brand or cand_brand in src_brand):
        score += 8.0
        reasons.append(f"Matching brand: {candidate.get('brand')}")

    src_color = (source.get("item_color") or "").strip().lower()
    cand_color = (candidate.get("item_color") or "").strip().lower()
    if src_color and cand_color and (src_color == cand_color or src_color in cand_color or cand_color in src_color):
        score += 6.0
        reasons.append(f"Matching color: {candidate.get('item_color')}")

    # 5. Date proximity (up to 10 pts)
    d1 = _parse_date(source.get("date_occurred", ""))
    d2 = _parse_date(candidate.get("date_occurred", ""))
    if d1 and d2:
        lost_date = d1 if source.get("report_type") == "lost" else d2
        found_date = d2 if source.get("report_type") == "lost" else d1
        delta_days = (found_date - lost_date).days
        if 0 <= delta_days <= 2:
            score += 10.0
            reasons.append("Reported within 48 hours")
        elif -1 <= delta_days <= 7:
            score += 6.0
            reasons.append("Reported within the same week")
        elif -3 <= delta_days <= 14:
            score += 3.0

    # Require at least some topical signal (category + keywords/brand/color or strong keywords)
    if not all_hits and not (src_brand and src_brand == cand_brand) and src_cat != cand_cat:
        score = min(score, 20.0)

    final_score = int(min(99, round(score)))
    return {"score": final_score, "reasons": reasons[:4]}


def find_matches_for_item(
    conn: sqlite3.Connection,
    item: dict[str, Any],
    min_score: int = 35,
    limit: int = 5,
) -> list[dict[str, Any]]:
    opposite_type = "found" if item["report_type"] == "lost" else "lost"
    placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
    rows = conn.execute(
        f"""
        SELECT i.*, u.full_name AS reporter_name, u.role AS reporter_role
        FROM items i
        JOIN users u ON u.id = i.reporter_id
        WHERE i.report_type = ?
          AND i.id != ?
          AND i.status IN ({placeholders})
        ORDER BY i.created_at DESC
        """,
        (opposite_type, item.get("id", -1), *ACTIVE_STATUSES),
    ).fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        cand = dict(row)
        match_info = compute_match(item, cand)
        if match_info["score"] >= min_score:
            cand["match_score"] = match_info["score"]
            cand["match_reasons"] = match_info["reasons"]
            results.append(cand)

    results.sort(key=lambda x: x["match_score"], reverse=True)
    return results[:limit]


def preview_matches_for_draft(
    conn: sqlite3.Connection,
    draft: dict[str, Any],
    min_score: int = 32,
    limit: int = 4,
) -> list[dict[str, Any]]:
    draft_with_id = dict(draft)
    draft_with_id["id"] = -1
    return find_matches_for_item(conn, draft_with_id, min_score=min_score, limit=limit)
