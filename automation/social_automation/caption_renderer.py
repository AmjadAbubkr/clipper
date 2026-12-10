# -*- coding: utf-8 -*-
"""Render Arabic Amiri captions onto AutoClip's clean exports."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .ffmpeg_runner import run_ffmpeg

PROJECT_DIR = Path(__file__).resolve().parents[2]
FONTS_DIR = PROJECT_DIR / "engine" / "neon" / "fonts"
AMIRI_QURAN_FONT = FONTS_DIR / "AmiriQuran-Regular.ttf"
SAFE_BOTTOM_PX = 230
SAFE_SIDE_PX = 80


def _parse_srt_time(value: str) -> int:
    match = re.fullmatch(r"(\d+):(\d{2}):(\d{2}),(\d{3})", value.strip())
    if not match:
        raise ValueError(f"Invalid SRT timestamp: {value}")
    hours, minutes, seconds, millis = map(int, match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def _ass_time(milliseconds: int) -> str:
    centiseconds = max(0, milliseconds // 10)
    hours, remainder = divmod(centiseconds, 360_000)
    minutes, remainder = divmod(remainder, 6_000)
    seconds, cs = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{cs:02d}"


def _wrap_phrase(text: str, limit: int = 30) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > limit:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _ass_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _clip_subtitles(srt_path: Path, clip_start_ms: int, clip_end_ms: int) -> list[tuple[int, int, str]]:
    raw = srt_path.read_text(encoding="utf-8-sig")
    blocks = re.split(r"\n\s*\n", raw.strip())
    captions: list[tuple[int, int, str]] = []
    for block in blocks:
        lines = block.strip().splitlines()
        time_line = next((line for line in lines if "-->" in line), None)
        if not time_line:
            continue
        start_text, end_text = (part.strip() for part in time_line.split("-->", 1))
        start_ms, end_ms = _parse_srt_time(start_text), _parse_srt_time(end_text)
        text_index = lines.index(time_line) + 1
        phrase = " ".join(line.strip() for line in lines[text_index:] if line.strip())
        phrase = re.sub(r"<[^>]+>", "", phrase).strip()
        if not phrase or end_ms <= clip_start_ms or start_ms >= clip_end_ms:
            continue
        local_start = max(0, start_ms - clip_start_ms)
        local_end = min(clip_end_ms - clip_start_ms, end_ms - clip_start_ms)
        if local_end > local_start:
            captions.append((local_start, local_end, phrase))
    return captions


def _write_ass(captions: list[tuple[int, int, str]], ass_path: Path) -> None:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Quran,Amiri Quran,52,&H00FFFFFF,&H0000D7FF,&H70000000,&H00000000,0,0,0,0,100,100,0,0,1,0,2,2,80,80,220,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for start_ms, end_ms, phrase in captions:
        lines = _wrap_phrase(phrase)
        if len(lines) > 2:
            raise RuntimeError("Caption exceeds two lines; edit the caption review SRT before rendering.")
        if not 800 <= end_ms - start_ms <= 4000:
            raise RuntimeError("Caption event must last 0.8 to 4 seconds; edit cue timing in the caption review SRT.")
        wrapped = "\\N".join(_ass_escape(line) for line in lines)
        if not wrapped:
            continue
        start, end = _ass_time(start_ms), _ass_time(end_ms)
        anchor = rf"\an2\pos(540,{1920 - SAFE_BOTTOM_PX})"
        # The shadow-only layer gives the text a soft cinematic halo; the white layer stays crisp.
        events.append(f"Dialogue: 0,{start},{end},Quran,,0,0,0,,{{{anchor}\\blur8\\shad9\\alpha&H80&\\c&H000000&}}{wrapped}")
        events.append(f"Dialogue: 1,{start},{end},Quran,,0,0,0,,{{{anchor}\\blur0\\shad2\\alpha&H00&\\c&HFFFFFF&}}{wrapped}")
    if not events:
        raise RuntimeError("No transcript captions overlap this clip; refusing to publish an uncaptioned render.")
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8-sig")


def _probe_target_fps(clean_video: Path) -> str:
    """Map source cadence to 24 or 30 fps (25 fps sources map to 24 to avoid uneven judder)."""
    source_probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=avg_frame_rate",
            "-of", "default=nokey=1:noprint_wrappers=1", str(clean_video),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    source_fps = source_probe.stdout.strip()
    fps = "24" if source_fps in {"24/1", "25/1"} else "30" if source_fps in {"30/1", "60/1"} else None
    if fps is None:
        raise RuntimeError(f"Unsupported source frame rate for TikTok render: {source_fps}")
    return fps


def render_captioned_clip(
    clean_video: Path,
    source_srt: Path | None,
    clip_start_ms: int,
    clip_end_ms: int,
    output_video: Path,
    trim_from_source: bool = False,
    captions_are_local: bool = False,
    # Default to 'none' (clean 1080x1920 vertical video with no burned-in subtitles);
    # 'ass' and 'remotion' remain available as opt-in caption engines.
    engine: str = "none",
    style: str = "highlight",
) -> Path:
    """Render a 1080x1920 vertical clip with optional captions ('none', 'ass', or 'remotion')."""
    if engine == "remotion":
        if source_srt is None:
            raise ValueError("source_srt is required when engine='remotion'")
        from .remotion_renderer import render_remotion_clip
        return render_remotion_clip(clean_video, source_srt, clip_start_ms, clip_end_ms,
                                    output_video, trim_from_source=trim_from_source,
                                    captions_are_local=captions_are_local, style=style)
    if engine not in {"none", "ass"}:
        raise ValueError("Caption engine must be none, ass, or remotion")

    output_video.parent.mkdir(parents=True, exist_ok=True)
    # Crop and scale the 16:9 landscape cut into a full-bleed 9:16 (1080x1920) TikTok frame.
    video_filter = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"

    if engine == "ass":
        if source_srt is None:
            raise ValueError("source_srt is required when engine='ass'")
        if not AMIRI_QURAN_FONT.is_file():
            raise RuntimeError(f"Required project font is missing: {AMIRI_QURAN_FONT}")
        captions = _clip_subtitles(source_srt, 0, clip_end_ms - clip_start_ms) if captions_are_local else _clip_subtitles(source_srt, clip_start_ms, clip_end_ms)
        from .quran_guard import require_verified
        for _, _, phrase in captions:
            require_verified(phrase, source_srt.parent)
        ass_path = output_video.with_suffix(".ass")
        _write_ass(captions, ass_path)

        def filter_path(path: Path) -> str:
            return path.resolve().as_posix().replace(":", r"\:").replace("'", r"\'")

        video_filter += f",subtitles=filename='{filter_path(ass_path)}':fontsdir='{filter_path(FONTS_DIR)}'"

    fps = _probe_target_fps(clean_video)
    command = ["-hide_banner", "-loglevel", "error"]
    if trim_from_source:
        # Place -ss/-t before -i for fast keyframe-assisted seeking on long source videos.
        command.extend([
            "-ss", f"{clip_start_ms / 1000:.3f}", "-i", str(clean_video),
            "-t", f"{(clip_end_ms - clip_start_ms) / 1000:.3f}",
        ])
    else:
        command.extend(["-i", str(clean_video)])
    command.extend([
        "-vf", video_filter, "-map", "0:v:0", "-map", "0:a:0", "-r", fps,
        "-fps_mode", "cfr", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-b:a", "192k", "-movflags", "+faststart",
    ])
    return run_ffmpeg(command, output_video, (clip_end_ms - clip_start_ms) / 1000)


