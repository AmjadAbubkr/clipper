# -*- coding: utf-8 -*-
"""Resolve API secrets without ever logging their values."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]


def get_secret(name: str) -> str | None:
    """Read process env, project .env, then the current user's environment registry."""
    value = os.environ.get(name, "").strip()
    if value:
        print(f"[SECRETS] {name}: found via process environment")
        return value

    env_file = PROJECT_DIR / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            key, separator, raw = line.partition("=")
            if separator and key.strip() == name:
                value = raw.strip().strip('"\'')
                if value:
                    print(f"[SECRETS] {name}: found via project .env")
                    return value

    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, _ = winreg.QueryValueEx(key, name)
            if str(value).strip():
                print(f"[SECRETS] {name}: found via HKCU\\Environment")
                return str(value).strip()
        except FileNotFoundError:
            pass
    return None
