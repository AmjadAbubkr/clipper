# -*- coding: utf-8 -*-
"""Shared helpers for safe, scheduled social uploads."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import re

from playwright.sync_api import Page

from .timezones import get_zone


def fill_schedule_fields(page: Page, schedule_dt_str: str) -> None:
    """Fill and verify visible semantic date/time fields; fail closed if absent."""
    scheduled = datetime.strptime(schedule_dt_str, "%Y-%m-%d %H:%M")
    now = datetime.now(get_zone("Africa/Lagos")).replace(tzinfo=None)
    if scheduled < now + timedelta(minutes=15) or scheduled > now + timedelta(days=10):
        raise RuntimeError("TikTok Studio schedule must be 15 minutes to 10 days ahead.")
    date_value = scheduled.strftime("%Y-%m-%d")
    time_value = scheduled.strftime("%H:%M")

    date_time = page.locator('input[type="datetime-local"]:visible').first
    if date_time.count():
        date_time.fill(f"{date_value}T{time_value}")
        if date_time.input_value() != f"{date_value}T{time_value}":
            raise RuntimeError("The platform did not accept the requested schedule date and time.")
        return

    date_input = page.locator('input[type="date"]:visible').first
    time_input = page.locator('input[type="time"]:visible').first
    if not date_input.count() or not time_input.count():
        raise RuntimeError("Schedule mode opened, but visible date and time fields were not found; nothing was submitted.")

    date_input.fill(date_value)
    time_input.fill(time_value)
    if date_input.input_value() != date_value or time_input.input_value()[:5] != time_value:
        raise RuntimeError("The platform did not accept the requested schedule date and time.")


def save_error_screenshot(page: Page, platform: str, video_path: Path) -> str | None:
    """Save each failed upload to a distinct log file and return its path."""
    safe_stem = re.sub(r"[^\w.-]+", "_", video_path.stem, flags=re.UNICODE).strip("._")[:80] or "clip"
    root = Path(__file__).resolve().parents[2]
    path = root / "automation" / "var" / "logs" / "social_posting" / f"{platform}_{safe_stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        page.screenshot(path=str(path))
        return str(path)
    except Exception:
        return None


def save_proof_screenshot(page: Page, video_path: Path, stage: str) -> str | None:
    """Save the pre-submit form or post-submit scheduled-list view for the ledger."""
    safe_stem = re.sub(r"[^\w.-]+", "_", video_path.stem, flags=re.UNICODE).strip("._")[:80] or "clip"
    root = Path(__file__).resolve().parents[2]
    path = root / "automation" / "var" / "logs" / "social_posting" / f"tiktok_{safe_stem}_{stage}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        page.screenshot(path=str(path), full_page=True)
        return str(path)
    except Exception:
        return None
