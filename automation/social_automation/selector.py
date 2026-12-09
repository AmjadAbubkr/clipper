# -*- coding: utf-8 -*-
"""Transcript-only clip selection with strict validation and response caching."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from .secrets_win import get_secret
from .cloud_captions import _generate_content, get_gemini_model

PROJECT_DIR = Path(__file__).resolve().parents[2]


def select_clips(transcript: str, transcript_path: Path, source_video: Path,
                 count: int = 3, min_s: int = 30, max_s: int = 120) -> list[dict]:
    key = get_secret("GEMINI_API_KEY") or get_secret("API_GEMINI_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is missing.")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=key)
    model = get_gemini_model(client)
    if not model:
        raise RuntimeError("No Flash-Lite model was returned by ListModels; set GEMINI_MODEL explicitly.")
    prompt = (f"Choose 6 non-overlapping compelling clips from this timestamped transcript. "
              f"Return JSON only: {{\"clips\":[{{\"start_s\":number,\"end_s\":number,"
              f"\"hook\":string,\"reason\":string,\"score\":number}}]}}. "
              f"Each duration must be {min_s}-{max_s} seconds. Transcript follows:\n{transcript}")
    cache_key = hashlib.sha256((transcript + prompt + model).encode("utf-8")).hexdigest()
    cache = PROJECT_DIR / "automation" / "var" / "cache" / f"{cache_key}.json"
    if cache.exists():
        candidates = json.loads(cache.read_text(encoding="utf-8"))
    else:
        response = _generate_content(client, model=model, contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0))
        candidates = json.loads(response.text)["clips"]
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(candidates, ensure_ascii=False, indent=2), encoding="utf-8")

    cue_times = {0.0}
    for block in re.split(r"\n\s*\n", transcript.strip()):
        match = re.search(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})\s+-->\s+(\d+):(\d{2}):(\d{2})[,.](\d{3})", block)
        if match:
            n = list(map(int, match.groups()))
            cue_times.update((n[0]*3600+n[1]*60+n[2]+n[3]/1000,
                              n[4]*3600+n[5]*60+n[6]+n[7]/1000))
    silences: list[float] = []
    detection = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(source_video),
                                "-vn", "-af", "silencedetect=noise=-35dB:d=0.4", "-f", "null", "-"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
    if detection.returncode:
        raise RuntimeError("Could not detect source silences; clip selection stopped.")
    silences = [float(value) for value in re.findall(r"silence_(?:start|end):\s*([\d.]+)", detection.stderr)]
    errors = []
    for attempt in range(2):
        valid = []
        for clip in candidates:
            try:
                start, end = float(clip["start_s"]), float(clip["end_s"])
                if not min_s <= end-start <= max_s:
                    raise ValueError("duration out of bounds")
                start = min(cue_times, key=lambda point: abs(point-start))
                end = min(cue_times, key=lambda point: abs(point-end))
                for label, value in (("start_s", start), ("end_s", end)):
                    near = [point for point in silences if abs(point-value) <= 1.5]
                    if near:
                        if label == "start_s":
                            start = min(near, key=lambda point: abs(point-value))
                        else:
                            end = min(near, key=lambda point: abs(point-value))
                if end-start < min_s or end-start > max_s:
                    raise ValueError("snapping moved duration out of bounds")
                valid.append({**clip, "start_s": start, "end_s": end})
            except (KeyError, TypeError, ValueError) as error:
                errors.append(str(error))
        valid.sort(key=lambda item: item["start_s"])
        if not errors and all(valid[i]["end_s"] <= valid[i+1]["start_s"] for i in range(len(valid)-1)) and len(valid) >= count:
            return sorted(valid, key=lambda item: float(item.get("score", 0)), reverse=True)[:count]
        if attempt == 0:
            reasons = errors[-6:] or ["candidate list overlaps or has fewer valid clips than requested"]
            feedback = "Validation errors: " + ", ".join(reasons) + ". Return corrected JSON only."
            response = _generate_content(client, model=model, contents=prompt + "\n" + feedback,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0))
            candidates = json.loads(response.text)["clips"]
            cache.write_text(json.dumps(candidates, ensure_ascii=False, indent=2), encoding="utf-8")
    raise RuntimeError("Transcript clip selection failed validation: " + ", ".join(errors[-10:]))
