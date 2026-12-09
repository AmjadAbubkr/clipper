# -*- coding: utf-8 -*-
"""
tools/social_automation/instagram_publisher.py
----------------------------------------------
Purpose:
    Robust Playwright automation for Instagram Web Reels.
    URL: https://www.instagram.com
"""

from __future__ import annotations
import time
import logging
import re
from pathlib import Path
from typing import Dict, Any
from playwright.sync_api import BrowserContext, Page
from .publish_helpers import fill_schedule_fields, save_error_screenshot

logger = logging.getLogger("instagram_publisher")

INSTAGRAM_URL = "https://www.instagram.com"

def publish_or_schedule_instagram(
    context: BrowserContext,
    video_path: Path,
    title: str,
    caption: str,
    schedule_dt_str: str | None = None,
    headless: bool = False
) -> Dict[str, Any]:
    """
    Uploads a Reel to Instagram and schedules or posts it.
    Uses 'domcontentloaded' to avoid networkidle timeouts.
    """
    if not video_path.exists():
        return {"status": "failed", "error": f"Video file not found: {video_path}"}

    page: Page = context.new_page()
    try:
        print(f"[INSTAGRAM] Navigating to Instagram: {INSTAGRAM_URL}")
        page.goto(INSTAGRAM_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(3)

        # Check if user is logged in
        if "accounts/login" in page.url.lower() or page.locator('input[name="username"]:visible, input[name="password"]:visible').count():
            raise RuntimeError("Not logged in to Instagram in the dedicated social Chrome profile. Run 1_LOGIN_SETUP.bat first.")

        # 1. Click "Create" on the left navigation bar
        print("[INSTAGRAM] Opening Create dialog...")
        create_btn = page.locator('svg[aria-label="New post"], svg[aria-label="Post"], text="Create", a:has-text("Create"), svg[aria-label="إنشاء"], a:has-text("إنشاء")').first
        create_btn.wait_for(state="visible", timeout=30000)
        create_btn.click()
        time.sleep(2)

        # 2. Upload video file
        print(f"[INSTAGRAM] Selecting video file: {video_path.name}")
        file_input = page.locator('input[type="file"]').first
        file_input.wait_for(state="attached", timeout=30000)
        file_input.set_input_files(str(video_path))
        time.sleep(4)

        # Dismiss "Video posts are now shared as reels" modal if shown
        for dismiss_text in ["OK", "Continue", "موافق", "متابعة"]:
            dismiss_btn = page.locator(f'button:has-text("{dismiss_text}")')
            if dismiss_btn.count() > 0:
                dismiss_btn.first.click()
                time.sleep(1)

        # 3. Advance through Next buttons (Crop & Filters)
        print("[INSTAGRAM] Advancing through crop & filter steps...")
        for _ in range(2):
            next_btn = page.locator('div[role="button"]:has-text("Next"), button:has-text("Next"), div[role="button"]:has-text("التالي"), button:has-text("التالي")').first
            if next_btn.count() > 0:
                next_btn.click()
                time.sleep(2)

        # 4. Fill caption and hashtags
        print("[INSTAGRAM] Writing caption...")
        caption_area = page.locator('div[aria-label="Write a caption..."], div[aria-label="كتابة شرح توضيحي..."], div[contenteditable="true"]').first
        if caption_area.count() > 0:
            caption_area.click()
            full_caption = f"{title}\n\n{caption}".strip()
            page.keyboard.insert_text(full_caption)
        time.sleep(2)

        # 5. Advanced Settings & Schedule Toggle
        is_scheduled = False
        if schedule_dt_str:
            print(f"[INSTAGRAM] Configuring schedule for: {schedule_dt_str}")
            adv_settings = page.get_by_text(re.compile(r"^(Advanced settings|إعدادات متقدمة)$", re.IGNORECASE), exact=True).first
            adv_settings.wait_for(state="visible", timeout=15000)
            adv_settings.click()
            time.sleep(1)
            schedule_toggle = page.get_by_text(re.compile(r"^(Schedule this post|Schedule|جدولة هذا المنشور|جدولة)$", re.IGNORECASE), exact=True).first
            schedule_toggle.wait_for(state="visible", timeout=15000)
            schedule_toggle.click()
            time.sleep(1)
            fill_schedule_fields(page, schedule_dt_str)
            is_scheduled = True
            print("[INSTAGRAM] Schedule mode and requested date/time verified.")

        # 6. Click Share / Schedule
        if schedule_dt_str and not is_scheduled:
            raise RuntimeError("Schedule date/time was not confirmed; nothing was submitted.")
        submit_pattern = r"^(Schedule|جدولة)$" if schedule_dt_str else r"^(Share|مشاركة)$"
        share_btn = page.locator('button:visible, [role="button"]:visible').filter(has_text=re.compile(submit_pattern, re.IGNORECASE)).last
        share_btn.wait_for(state="visible", timeout=30000)
        print("[INSTAGRAM] Submitting reel...")
        share_btn.click()

        time.sleep(10)
        print("[INSTAGRAM] Submission button was accepted; checking for a platform confirmation.")
        confirmation = page.get_by_text(re.compile(r"(scheduled|shared|your reel has been shared|تمت الجدولة|تمت المشاركة)", re.IGNORECASE)).count() > 0

        return {
            "status": "submitted" if confirmation else "submitted_unconfirmed",
            "platform": "instagram",
            "video": video_path.name,
            "scheduled": is_scheduled,
            "schedule_time": schedule_dt_str,
            "error": None if confirmation else "Submit was clicked, but Instagram's confirmation message was not detected. Check Professional dashboard.",
        }

    except Exception as e:
        error_img = save_error_screenshot(page, "instagram", video_path)
        if error_img:
            print(f"[INSTAGRAM] Error screenshot saved: {error_img}")
        return {"status": "failed", "platform": "instagram", "error": str(e), "screenshot": error_img}
    finally:
        page.close()
