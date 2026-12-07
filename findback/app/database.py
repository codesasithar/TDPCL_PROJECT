"""SQLite database initialization and helpers."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "findback.db"


def get_db_path() -> Path:
    env_path = os.environ.get("FINDBACK_DB_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def get_connection() -> sqlite3.Connection:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('student', 'staff', 'admin')) DEFAULT 'student',
    department TEXT DEFAULT '',
    campus_id TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tag_code TEXT UNIQUE NOT NULL,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    asset_name TEXT NOT NULL,
    category TEXT NOT NULL,
    brand TEXT DEFAULT '',
    color TEXT DEFAULT '',
    public_note TEXT DEFAULT '',
    preferred_dropoff TEXT DEFAULT 'Main Security Desk',
    is_lost INTEGER NOT NULL DEFAULT 0,
    scan_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_code TEXT UNIQUE NOT NULL,
    report_type TEXT NOT NULL CHECK(report_type IN ('lost', 'found')),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    campus_zone TEXT NOT NULL,
    location_detail TEXT DEFAULT '',
    item_color TEXT DEFAULT '',
    brand TEXT DEFAULT '',
    date_occurred TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('open', 'matched', 'in_custody', 'claim_pending', 'recovered', 'archived')) DEFAULT 'open',
    custody_location TEXT DEFAULT '',
    verification_question TEXT DEFAULT '',
    image_path TEXT DEFAULT '',
    reporter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    linked_tag_id INTEGER REFERENCES asset_tags(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tag_scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tag_id INTEGER NOT NULL REFERENCES asset_tags(id) ON DELETE CASCADE,
    finder_name TEXT NOT NULL,
    finder_contact TEXT DEFAULT '',
    found_zone TEXT NOT NULL,
    message TEXT NOT NULL,
    dropoff_status TEXT DEFAULT 'With Finder',
    linked_item_id INTEGER REFERENCES items(id) ON DELETE SET NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    claimant_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    matched_item_id INTEGER REFERENCES items(id) ON DELETE SET NULL,
    proof_answer TEXT NOT NULL,
    notes TEXT DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('pending', 'approved', 'rejected', 'completed')) DEFAULT 'pending',
    handover_code TEXT UNIQUE,
    handover_pin TEXT DEFAULT '',
    verified_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    verified_at TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    claim_id INTEGER REFERENCES claims(id) ON DELETE CASCADE,
    sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    link TEXT DEFAULT '/dashboard',
    kind TEXT DEFAULT 'info',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_items_type_status ON items(report_type, status);
CREATE INDEX IF NOT EXISTS idx_items_zone ON items(campus_zone);
CREATE INDEX IF NOT EXISTS idx_items_category ON items(category);
CREATE INDEX IF NOT EXISTS idx_asset_tags_code ON asset_tags(tag_code);
CREATE INDEX IF NOT EXISTS idx_claims_item ON claims(item_id);
CREATE INDEX IF NOT EXISTS idx_claims_handover ON claims(handover_code);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, is_read);
"""


def init_db() -> None:
    with db_session() as conn:
        conn.executescript(SCHEMA_SQL)
