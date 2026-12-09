# -*- coding: utf-8 -*-
"""Convert editable SRT cues into Remotion's word-timed Caption objects."""

from __future__ import annotations

import re
import json
from pathlib import Path

from .caption_renderer import _clip_subtitles


def captions_from_word_timestamps(words: list[dict]) -> list[dict]:
    """Map timestamped words to the Caption[] contract without changing their text."""
    result = []
    for word in words:
        text = str(word.get("text", ""))
        start = int(word["startMs"])
        end = int(word["endMs"])
        if not text.strip() or end <= start:
            continue
        result.append({"text": (" " if result else "") + text.lstrip(), "startMs": start,
                       "endMs": end, "timestampMs": int(word.get("timestampMs", (start + end) // 2)),
                       "confidence": word.get("confidence")})
    return result


def captions_from_json3(path: Path) -> list[dict]:
    return captions_from_word_timestamps(raw_words_from_json3(path))


def raw_words_from_json3(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    words = []
    for event in payload.get("events", []):
        segments = event.get("segs") or []
        base = int(event.get("tStartMs", 0))
        event_end = base + int(event.get("dDurationMs", 0))
        points = [(base + int(segment.get("tOffsetMs", 0)), str(segment.get("utf8", ""))) for segment in segments]
        for index, (begin, raw) in enumerate(points):
            stop = points[index + 1][0] if index + 1 < len(points) else event_end
            parts = re.findall(r"\S+", raw)
            for part_index, part in enumerate(parts):
                start = begin + round(max(1, stop - begin) * part_index / len(parts))
                end = begin + round(max(1, stop - begin) * (part_index + 1) / len(parts))
                words.append({"text": part, "startMs": start, "endMs": max(start + 1, end), "confidence": None})
    return words


def captions_from_srt(path: Path, start_ms: int, end_ms: int, *, local: bool = False) -> list[dict]:
    cues = _clip_subtitles(path, 0 if local else start_ms, end_ms - start_ms if local else end_ms)
    result = []
    for cue_start, cue_end, phrase in cues:
        words = re.findall(r"\S+", phrase)
        if not words:
            continue
        span = cue_end - cue_start
        if span <= 0:
            raise ValueError("Caption cue end must be after its start")
        for index, word in enumerate(words):
            word_start = cue_start + round(span * index / len(words))
            word_end = cue_start + round(span * (index + 1) / len(words))
            result.append({
                "text": (" " if index or result else "") + word,
                "startMs": word_start,
                "endMs": word_end,
                "timestampMs": (word_start + word_end) // 2,
                "confidence": None,
            })
    return result


def captions_from_review_srt(path: Path, duration_ms: int, word_times: list[dict]) -> list[dict]:
    """Keep original per-word times when text count matches; redistribute edited cue words otherwise."""
    result = []
    for cue_start, cue_end, phrase in _clip_subtitles(path, 0, duration_ms):
        words = re.findall(r"\S+", phrase)
        matching = [item for item in word_times
                    if item["endMs"] > cue_start and item["startMs"] < cue_end]
        if len(words) != len(matching):
            span = cue_end - cue_start
            times = [(cue_start + round(span * i / len(words)),
                      cue_start + round(span * (i + 1) / len(words))) for i in range(len(words))]
        else:
            times = [(max(cue_start, item["startMs"]), min(cue_end, item["endMs"])) for item in matching]
        for index, (word, (start, end)) in enumerate(zip(words, times)):
            result.append({"text": (" " if result else "") + word, "startMs": start, "endMs": max(start + 1, end),
                           "timestampMs": (start + end) // 2, "confidence": None})
    return result
