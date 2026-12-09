# -*- coding: utf-8 -*-
"""
tools/social_automation/tiktok_publisher.py
-------------------------------------------
Purpose:
    Robust Playwright automation for TikTok Creator Studio.
    URL: https://www.tiktok.com/creator-center/upload
"""

from __future__ import annotations
import time
import logging
import re
from pathlib import Path
from typing import Dict, Any
from playwright.sync_api import BrowserContext, Page
from .publish_helpers import fill_schedule_fields, save_error_screenshot, save_proof_screenshot

logger = logging.getLogger("tiktok_publisher")

TIKTOK_UPLOAD_URL = "https://www.tiktok.com/creator-center/upload"

def publish_or_schedule_tiktok(
    context: BrowserContext,
    video_path: Path,
    title: str,
    caption: str,
    schedule_dt_str: str | None = None,
    headless: bool = False,
    unattended: bool = False,
) -> Dict[str, Any]:
    """
    Uploads a video to TikTok and schedules it or posts.
    Uses 'domcontentloaded' instead of 'networkidle' to avoid timeouts.
    """
    if not video_path.exists():
        return {"status": "failed", "error": f"Video file not found: {video_path}"}

    page: Page = context.new_page()
    submit_clicked = False
    try:
        print(f"[TIKTOK] Navigating to TikTok Creator Center: {TIKTOK_UPLOAD_URL}")
        # Use domcontentloaded: TikTok continuously polls analytics so networkidle times out
        page.goto(TIKTOK_UPLOAD_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(3)

        # Check if user is logged in
        if "login" in page.url.lower() or page.locator('input[name="username"]:visible, input[type="password"]:visible').count():
            raise RuntimeError("Not logged in to TikTok in the dedicated social Chrome profile. Run 1_LOGIN_SETUP.bat first.")
        interstitial = page.get_by_text(re.compile(r"captcha|security verification|two.step verification|verify it's you", re.IGNORECASE)).count()
        if interstitial:
            raise RuntimeError("TikTok needs human captcha/2FA verification. Complete it in the headed browser, then retry.")

        # 1. Locate file input
        print(f"[TIKTOK] Selecting video file: {video_path.name}")
        file_input = page.locator('input[type="file"]').first
        file_input.wait_for(state="attached", timeout=30000)
        file_input.set_input_files(str(video_path))

        # 2. Wait for upload to complete and form fields to become available
        print("[TIKTOK] Video uploaded. Waiting for title & caption editor...")
        # Caption box is either a contenteditable div or textarea
        caption_selector = 'div[contenteditable="true"], textarea, div[class*="caption"]'
        page.wait_for_selector(caption_selector, timeout=60000)
        time.sleep(2)

        # Fill caption and hashtags
        print("[TIKTOK] Entering caption...")
        caption_box = page.locator(caption_selector).first
        caption_box.click()
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        
        full_text = f"{title}\n\n{caption}".strip()
        counter = page.get_by_text(re.compile(r"^\d+\s*/\s*\d+$")).all_text_contents()
        limits = [int(value) for text in counter for value in re.findall(r"\d+\s*/\s*(\d+)", text)]
        if limits:
            full_text = full_text[:min(limits)]
        page.keyboard.insert_text(full_text)
        time.sleep(2)

        # 3. Schedule toggle
        is_scheduled = False
        if schedule_dt_str:
            print(f"[TIKTOK] Configuring schedule for: {schedule_dt_str}")
            schedule_toggle = page.get_by_text(re.compile(r"^(Schedule(?: video)?|定时发布|排期)$", re.IGNORECASE), exact=True).first
            schedule_toggle.wait_for(state="visible", timeout=15000)
            schedule_toggle.click()
            time.sleep(1)
            fill_schedule_fields(page, schedule_dt_str)
            timezone_text = page.locator("body").inner_text()
            if not re.search(r"Africa/Lagos|Lagos|UTC\s*\+?1|GMT\s*\+?1", timezone_text, re.IGNORECASE):
                raise RuntimeError("TikTok Studio timezone is not visibly confirmed as Africa/Lagos; nothing was submitted.")
            is_scheduled = True
            print("[TIKTOK] Schedule fields accepted by the UI.")

        # 4. Click Submit / Schedule / Post
        if schedule_dt_str and not is_scheduled:
            raise RuntimeError("Schedule date/time was not confirmed; nothing was submitted.")
        submit_pattern = r"^(Schedule(?: video)?|定时发布)$" if schedule_dt_str else r"^(Post|发布)$"
        submit_btn = page.locator('button:visible, [role="button"]:visible').filter(has_text=re.compile(submit_pattern, re.IGNORECASE)).last
        submit_btn.wait_for(state="visible", timeout=30000)
        form_screenshot = save_proof_screenshot(page, video_path, "before_schedule")
        if not unattended:
            input("Review the TikTok Studio form and screenshot. Press ENTER to click Schedule, or Ctrl+C to stop: ")
        print("[TIKTOK] Clicking Schedule.")
        submit_btn.click()
        submit_clicked = True
        time.sleep(5)
        # Only a matching row in Studio's scheduled content view counts as proof.
        content_link = page.get_by_role("link", name=re.compile(r"^Content$", re.IGNORECASE)).first
        content_view_open = bool(content_link.count())
        if content_view_open:
            content_link.click()
        scheduled_tab = page.get_by_text(re.compile(r"^Scheduled$", re.IGNORECASE), exact=True).first
        scheduled_view_open = bool(scheduled_tab.count())
        if scheduled_view_open:
            scheduled_tab.click()
        page.wait_for_timeout(3000)
        proof_text = page.locator("body").inner_text()
        caption_start = full_text[:min(40, len(full_text))].strip()
        has_caption = bool(caption_start) and caption_start in proof_text
        has_time = bool(schedule_dt_str) and all(part in proof_text for part in schedule_dt_str.split())
        screenshot = save_proof_screenshot(page, video_path, "scheduled_list")
        verified = is_scheduled and content_view_open and scheduled_view_open and has_caption and has_time and bool(screenshot)

        return {
            "status": "scheduled_verified" if verified else "scheduled_unverified",
            "platform": "tiktok",
            "video": video_path.name,
            "scheduled": is_scheduled,
            "schedule_time": schedule_dt_str,
            "error": None if verified else "not confirmed: no matching caption and schedule time were proven in TikTok Studio > Content > Scheduled.",
            "screenshot": screenshot or form_screenshot,
        }

    except Exception as e:
        error_img = save_error_screenshot(page, "tiktok", video_path)
        if error_img:
            print(f"[TIKTOK] Error screenshot saved: {error_img}")
        return {"status": "scheduled_unverified" if submit_clicked else "failed", "platform": "tiktok", "error": str(e), "screenshot": error_img}
    finally:
        page.close()
