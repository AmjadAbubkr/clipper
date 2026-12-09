# -*- coding: utf-8 -*-
"""
tools/social_automation/browser.py
-----------------------------------
Purpose:
    Manages Playwright access to the dedicated persistent TikTok profile.
"""

from __future__ import annotations
import logging
from pathlib import Path
from typing import Generator
from contextlib import contextmanager
from playwright.sync_api import sync_playwright, BrowserContext

logger = logging.getLogger("browser")

# Keep TikTok's headed browser state isolated from other accounts.
PROFILE_DIR = Path(__file__).resolve().parents[2] / "automation" / "var" / "browser_profile" / "tiktok"
PROFILE_DIR.mkdir(parents=True, exist_ok=True)

CHROME_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--start-maximized",
    "--no-sandbox",
    "--disable-infobars"
]

@contextmanager
def get_browser_context(headless: bool = False) -> Generator[BrowserContext, None, None]:
    """
    Launch the dedicated persistent Chrome profile; do not attach to a shared session.
    """
    with sync_playwright() as p:
        print(f"[BROWSER] Opening the dedicated TikTok profile: {PROFILE_DIR}")
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            channel="chrome",
            headless=headless,
            viewport=None,
            args=CHROME_ARGS,
            locale="en-US",
            timezone_id="Africa/Lagos"
        )
        try:
            yield context
        finally:
            context.close()


def verify_social_login(context: BrowserContext) -> dict[str, bool]:
    """Detect TikTok login redirects and visible login forms."""
    result: dict[str, bool] = {}
    checks = (("tiktok", "https://www.tiktok.com/creator-center/upload?lang=en",
               'input[name="username"]:visible, input[type="password"]:visible'),)
    for platform, url, login_form in checks:
        page = context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(1000)
            is_login_url = "login" in page.url.lower()
            has_login_form = page.locator(login_form).count() > 0
            result[platform] = not is_login_url and not has_login_form
        except Exception as error:
            logger.warning("Could not verify %s login: %s", platform, error)
            result[platform] = False
        finally:
            page.close()
    return result

def run_login_setup() -> bool:
    """
    Interactive login helper.
    """
    print("=" * 60)
    print("TikTok Login Setup")
    print("=" * 60)
    print(f"Profile Storage Location: {PROFILE_DIR}")
    print("\nA Chrome window will open.")
    print("1. Log in to TikTok in the opened browser window.")
    print("2. Complete any captcha or 2FA prompts yourself.")
    print("3. Return to this terminal and press ENTER.")
    print("=" * 60)

    input("\nPress ENTER to launch the Chrome browser window...")

    with get_browser_context(headless=False) as ctx:
        page_tiktok = ctx.new_page()
        page_tiktok.goto("https://www.tiktok.com/login?lang=en", wait_until="domcontentloaded")
        
        input("\n>>> Finish sign-in and verification, then press ENTER here: ")

        # Verify the same upload destinations used by the scheduler before claiming success.
        ready = verify_social_login(ctx)
        tiktok_ready = ready["tiktok"]
        if not tiktok_ready:
            print("\n[NOT VERIFIED] TikTok sign-in is still missing.")
            print("Complete sign-in in the social Chrome window, then run 1_LOGIN_SETUP.bat again.")
            return False

        print("\n[VERIFIED] TikTok is signed in on the dedicated profile.")
        return True

if __name__ == "__main__":
    raise SystemExit(0 if run_login_setup() else 2)
