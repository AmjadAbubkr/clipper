# -*- coding: utf-8 -*-
"""Backward-compatible entry point for the dedicated social-profile login flow."""

from __future__ import annotations

import sys

from .browser import run_login_setup


def copy_session() -> bool:
    """Open the shared profile for sign-in instead of copying encrypted cookies."""
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    print("Cookie cloning is disabled because it can split or break browser sessions.")
    print("Sign in once in the dedicated social profile used by the scheduler.")
    return run_login_setup()


if __name__ == "__main__":
    raise SystemExit(0 if copy_session() else 2)
