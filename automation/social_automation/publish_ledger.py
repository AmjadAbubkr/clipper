# -*- coding: utf-8 -*-
"""SQLite ledger that makes TikTok scheduling retries safe and auditable."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .timezones import get_zone

LEDGER_PATH = Path(__file__).resolve().parents[2] / "automation" / "var" / "publish_ledger.sqlite"
NON_RETRYABLE_STATES = {"attempting", "ambiguous", "scheduled_unverified", "scheduled_verified"}


def blocks_retry(state: str | None) -> bool:
    return state in NON_RETRYABLE_STATES


def connect(path: Path = LEDGER_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS publish_ledger (
        video_sha256 TEXT NOT NULL, platform TEXT NOT NULL, state TEXT NOT NULL,
        schedule_utc TEXT, schedule_lagos TEXT, caption_sha256 TEXT,
        screenshot_path TEXT, updated_utc TEXT NOT NULL,
        PRIMARY KEY(video_sha256, platform))""")
    db.commit()
    return db


def mark_stale_attempts_ambiguous(db_path: Path = LEDGER_PATH) -> None:
    """Run once at scheduler startup; a previous process may have died mid-submit."""
    db = connect(db_path)
    db.execute("UPDATE publish_ledger SET state='ambiguous', updated_utc=? WHERE state='attempting'",
               (datetime.now(timezone.utc).isoformat(),))
    db.commit()
    db.close()


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def set_state(path: Path, platform: str, state: str, *, schedule_utc: str | None = None,
              schedule_lagos: str | None = None, caption: str = "",
              screenshot_path: str | None = None, db_path: Path = LEDGER_PATH) -> None:
    if state not in {"planned", "attempting", "scheduled_unverified", "scheduled_verified", "failed", "ambiguous"}:
        raise ValueError(f"Invalid publish state: {state}")
    db = connect(db_path)
    db.execute("""INSERT INTO publish_ledger VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(video_sha256, platform) DO UPDATE SET state=excluded.state,
        schedule_utc=excluded.schedule_utc, schedule_lagos=excluded.schedule_lagos,
        caption_sha256=excluded.caption_sha256, screenshot_path=excluded.screenshot_path,
        updated_utc=excluded.updated_utc""",
        (digest(path), platform, state, schedule_utc, schedule_lagos,
         hashlib.sha256(caption.encode("utf-8")).hexdigest(), screenshot_path,
         datetime.now(timezone.utc).isoformat()))
    db.commit()
    db.close()


def state_for(path: Path, platform: str, db_path: Path = LEDGER_PATH) -> str | None:
    db = connect(db_path)
    row = db.execute("SELECT state FROM publish_ledger WHERE video_sha256=? AND platform=?",
                     (digest(path), platform)).fetchone()
    db.close()
    return row[0] if row else None


def reserved_slots(platform: str = "tiktok", timezone_name: str = "Africa/Lagos",
                   db_path: Path = LEDGER_PATH) -> set[str]:
    """Return slot keys reserved by any non-retryable ledger record."""
    db = connect(db_path)
    rows = db.execute("SELECT schedule_utc FROM publish_ledger WHERE platform=? AND state IN "
                      "('planned','attempting','ambiguous','scheduled_unverified','scheduled_verified')", (platform,)).fetchall()
    db.close()
    zone = get_zone(timezone_name)
    result = set()
    for (value,) in rows:
        if value:
            result.add(datetime.fromisoformat(value).astimezone(zone).strftime("%Y-%m-%d %H:%M"))
    return result
