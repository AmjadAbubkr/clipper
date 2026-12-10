# -*- coding: utf-8 -*-
"""Render a captioned vertical clip with the local Remotion composition."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
import time
from uuid import uuid4

from .ffmpeg_runner import _binary, run_supervised
from .remotion_captions import (captions_from_review_srt, captions_from_srt,
                                raw_words_from_json3)

PROJECT_DIR = Path(__file__).resolve().parents[2]
REMOTION_DIR = PROJECT_DIR / "tools" / "captions_remotion"
BENCHMARK_FILE = PROJECT_DIR / "automation" / "var" / "remotion_benchmark.json"


def _fps(path: Path) -> int:
    result = subprocess.run([_binary("ffprobe"), "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=avg_frame_rate", "-of", "default=nw=1:nk=1", str(path)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    value = result.stdout.strip()
    source_fps = float(Fraction(value))
    if source_fps == 25:
        return 24
    if source_fps in {24, 30, 60}:
        return 24 if source_fps == 24 else 30
    raise RuntimeError(f"Unsupported source frame rate: {value}")


def render_remotion_clip(clean_video: Path, source_srt: Path, start_ms: int, end_ms: int,
                         output_video: Path, *, trim_from_source: bool = False,
                         captions_are_local: bool = False, style: str = "highlight") -> Path:
    if style not in {"highlight", "pop", "box"}:
        raise ValueError("Caption style must be highlight, pop, or box")
    font = PROJECT_DIR / "engine" / "neon" / "fonts" / "AmiriQuran-Regular.ttf"
    if not font.is_file():
        raise RuntimeError(f"Required project font is missing: {font}")
    duration = (end_ms - start_ms) / 1000
    if duration <= 0:
        raise ValueError("Clip end must be after clip start")
    from .quran_guard import require_verified
    word_file = source_srt.with_suffix(".words.json")
    json3_file = source_srt.with_suffix(".json3")
    has_absolute_word_times = word_file.is_file() or json3_file.is_file()
    if word_file.is_file():
        raw_word_times = json.loads(word_file.read_text(encoding="utf-8"))
        words = captions_from_review_srt(source_srt, end_ms - start_ms, raw_word_times)
    elif json3_file.is_file():
        raw_word_times = raw_words_from_json3(json3_file)
        words = captions_from_review_srt(source_srt, end_ms - start_ms, raw_word_times)
    else:
        words = captions_from_srt(source_srt, start_ms, end_ms, local=captions_are_local)
    if has_absolute_word_times:
        window_start = start_ms
        window_end = end_ms
        shift = start_ms
        words = [{**word, "startMs": max(word["startMs"], window_start) - shift,
                  "endMs": min(word["endMs"], window_end) - shift}
                 for word in words if word["endMs"] > window_start and word["startMs"] < window_end]
    require_verified(" ".join(item["text"].strip() for item in words), source_srt.parent)
    fps = _fps(clean_video)
    limit_minutes = float(os.environ.get("REMOTION_MAX_RENDER_MINUTES", "15"))
    benchmark = None
    if duration > 30 and not BENCHMARK_FILE.is_file():
        raise RuntimeError("Run a 30-second Remotion benchmark first; use --caption-engine ass until its runtime is recorded.")
    if BENCHMARK_FILE.is_file():
        benchmark = json.loads(BENCHMARK_FILE.read_text(encoding="utf-8"))
        estimate_minutes = duration * float(benchmark["render_seconds"]) / float(benchmark["sample_seconds"]) / 60
        if estimate_minutes > limit_minutes:
            raise RuntimeError(f"Estimated Remotion render time {estimate_minutes:.1f} minutes exceeds "
                               f"REMOTION_MAX_RENDER_MINUTES={limit_minutes:g}; use --caption-engine ass.")
    # Remotion renders far slower than realtime on CPU; budget from the recorded
    # benchmark when available so a healthy render is never killed mid-flight.
    if benchmark is None:
        timeout_s = max(600.0, 40.0 * duration)
    else:
        estimate_seconds = duration * float(benchmark["render_seconds"]) / float(benchmark["sample_seconds"])
        timeout_s = max(300.0, estimate_seconds * 2.5 + 120)
    source_start_s = start_ms / 1000 if trim_from_source else 0

    public = REMOTION_DIR / "public"
    media_dir = public / "inputs"
    media_dir.mkdir(parents=True, exist_ok=True)
    staged = media_dir / f"{uuid4().hex}_{clean_video.name}"
    os.link(clean_video, staged)
    fonts_dir = public / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    public_font = fonts_dir / font.name
    if not public_font.exists():
        shutil.copy2(font, public_font)
    props_path = output_video.with_suffix(".props.json")
    props_path.parent.mkdir(parents=True, exist_ok=True)
    props_path.write_text(json.dumps({
        "videoFile": f"inputs/{staged.name}", "startS": source_start_s,
        "endS": source_start_s + duration, "fps": fps, "lang": "ar",
        "style": style, "captions": words,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    cores = os.cpu_count() or 2
    concurrency = max(1, cores // 2)
    node = shutil.which("node")
    cli = REMOTION_DIR / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
    if not node or not cli.is_file():
        raise RuntimeError("Install the pinned Remotion packages with npm install before rendering")
    command = [node, str(cli), "render", "index.tsx", "CaptionedClip",
               f"--props={props_path}", "--codec=h264", "--crf=18", "--width=1080",
               "--height=1920", f"--fps={fps}", f"--concurrency={concurrency}",
               f"--public-dir={public}", "--audio-codec=aac", "--audio-bitrate=192k",
               "--license-key=free-license"]
    try:
        started = time.monotonic()
        result = run_supervised(command, output_video, duration, label="Remotion", cwd=REMOTION_DIR,
                                timeout_s=timeout_s)
        if abs(duration - 30) < 0.01:
            BENCHMARK_FILE.parent.mkdir(parents=True, exist_ok=True)
            BENCHMARK_FILE.write_text(json.dumps({"sample_seconds": duration,
                                                  "render_seconds": round(time.monotonic() - started, 3)}, indent=2),
                                       encoding="utf-8")
        return result
    finally:
        # This staging link is generated by this invocation; the source file remains untouched.
        if staged.exists():
            staged.unlink()
