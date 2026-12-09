# -*- coding: utf-8 -*-
"""Local fuzzy matching that blocks suspected Quran spans until human verification."""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
QURAN_PATH = PROJECT_DIR / "assets" / "quran" / "tanzil_uthmani.txt"


def normalize_arabic(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = re.sub(r"[\u064b-\u065f\u0670\u06d6-\u06ed\u0640]", "", value)
    return value.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"}))


@lru_cache(maxsize=2)
def _reference_windows(path_text: str) -> dict[str, list[tuple[str, str, str]]]:
    windows: dict[str, list[tuple[str, str, str]]] = {}
    path = Path(path_text)
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        pieces = line.split("|", 2)
        if len(pieces) == 3:
            words = normalize_arabic(pieces[2]).split()
            for size in range(4, min(12, len(words)) + 1):
                for offset in range(len(words) - size + 1):
                    phrase = " ".join(words[offset:offset + size])
                    windows.setdefault(words[offset], []).append((pieces[0], pieces[1], phrase))
    return windows


def suspects(text: str, path: Path = QURAN_PATH, threshold: float = 0.84) -> list[dict[str, object]]:
    words = normalize_arabic(text).split()
    reference = _reference_windows(str(path.resolve()))
    hits = []
    for size in range(4, min(12, len(words)) + 1):
        for offset in range(0, len(words) - size + 1):
            window = words[offset:offset + size]
            for surah, ayah, verse_window in reference.get(window[0], []):
                ratio = difflib.SequenceMatcher(a=" ".join(window), b=verse_window).ratio()
                if ratio >= threshold:
                    hits.append({"surah": int(surah), "ayah": int(ayah), "score": round(ratio, 3),
                                 "window": " ".join(words[offset:offset + size])})
    unique = {}
    for hit in hits:
        key = (hit["surah"], hit["ayah"])
        if key not in unique or hit["score"] > unique[key]["score"]:
            unique[key] = hit
    return list(unique.values())


def require_verified(text: str, review_dir: Path) -> None:
    """Block a Quran-like caption unless a human verified its matching verse text."""
    found = suspects(text)
    if not found:
        return
    review_path = review_dir / "quran_review.json"
    try:
        reviewed = json.loads(review_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        reviewed = []
    normalized = normalize_arabic(text)
    accepted = any(item.get("verified") is True
                   and (int(item.get("surah", 0)), int(item.get("ayah", 0))) in {(h["surah"], h["ayah"]) for h in found}
                   and normalize_arabic(str(item.get("verified_text", ""))) == normalized
                   for item in reviewed if isinstance(item, dict))
    if not accepted:
        report = "# QURAN_SUSPECT\n\n" + "\n".join(
            f"- {hit['surah']}:{hit['ayah']} (score {hit['score']}): `{hit['window']}`" for hit in found)
        (review_dir / "QURAN_SUSPECT.md").write_text(report + "\n", encoding="utf-8")
        raise RuntimeError(f"QURAN_SUSPECT: caption resembles Quran text. Human verification required in {review_path}.")
