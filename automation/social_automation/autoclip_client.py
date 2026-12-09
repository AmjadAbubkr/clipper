# -*- coding: utf-8 -*-
"""Download a source, use AutoClip for cloud-selected moments, and render house captions."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from .caption_renderer import _clip_subtitles, render_captioned_clip
from .cloud_captions import (
    extract_audio,
    generate_social_copy,
    require_gemini_key,
    select_clip_candidates,
    transcribe_audio,
    get_gemini_model,
    transcribe_groq,
    _format_srt_time,
)
from .secrets_win import get_secret

PROJECT_DIR = Path(__file__).resolve().parents[2]


def _server_command() -> str:
    """Find the AutoClip MCP executable beside this Python or on PATH."""
    configured = os.environ.get("AUTOCLIP_MCP_COMMAND", "").strip()
    if configured:
        return configured
    suffix = ".exe" if os.name == "nt" else ""
    sibling = Path(sys.executable).resolve().parent / f"autoclip-mcp{suffix}"
    command = str(sibling) if sibling.is_file() else shutil.which("autoclip-mcp")
    if not command:
        raise RuntimeError("AutoClip MCP was not found; run this workflow with its Python environment.")
    return command


def _payload(result: Any) -> dict[str, Any]:
    """Normalize MCP structured results and their JSON text fallback."""
    if getattr(result, "isError", False):
        messages = [getattr(block, "text", "") for block in getattr(result, "content", [])]
        raise RuntimeError("AutoClip MCP error: " + "\n".join(message for message in messages if message))
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured
    import json

    for block in getattr(result, "content", []):
        text = getattr(block, "text", "")
        if text:
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    raise RuntimeError("AutoClip returned no readable result.")


def _safe_name(value: str) -> str:
    return re.sub(r"[^\w.-]+", "_", value, flags=re.UNICODE).strip("._")[:80] or "source"


def _clean_clip_title(value: Any) -> str:
    title = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", str(value or ""))
    return re.sub(r"\s+", " ", title).strip()


def _download_source(source_url: str, output_dir: Path) -> tuple[Path, Path | None, str]:
    try:
        from yt_dlp import YoutubeDL
    except ImportError as error:
        raise RuntimeError("yt-dlp is required; run this workflow with the AutoClip Python environment.") from error

    parsed = urlparse(source_url)
    host = (parsed.hostname or "").lower().rstrip(".")
    allowed = host == "youtu.be" or host == "b23.tv" or any(
        host == domain or host.endswith("." + domain) for domain in ("youtube.com", "bilibili.com")
    )
    if parsed.scheme != "https" or not allowed:
        raise ValueError("Use a supported HTTPS YouTube or Bilibili video link.")

    output_dir.mkdir(parents=True, exist_ok=True)
    options = {
        "format": "bestvideo[height<=1920]+bestaudio/best[height<=1920]/best",
        "merge_output_format": "mp4",
        "outtmpl": str(output_dir / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": False,
        "no_warnings": False,
        # Prefer creator subtitles; original-language YouTube ASR is only a reviewable draft.
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": ["ar-orig", "ar", "en-orig", "en"],
        "subtitlesformat": "json3",
    }
    with YoutubeDL(options) as downloader:
        info = downloader.extract_info(source_url, download=True)
        candidates: list[Path] = []
        for item in info.get("requested_downloads", []) if isinstance(info, dict) else []:
            path = item.get("filepath") or item.get("_filename")
            if path:
                candidates.append(Path(path))
        candidates.extend(path for path in output_dir.glob("source.*") if path.suffix.lower() in {".mp4", ".mkv", ".mov", ".webm"})
        video_path = next((path for path in candidates if path.is_file()), None)
        if video_path is None:
            raise RuntimeError("yt-dlp completed without leaving a readable video file.")

        subtitles = info.get("subtitles", {}) if isinstance(info, dict) else {}
        automatic = info.get("automatic_captions", {}) if isinstance(info, dict) else {}
        source_language = str((info.get("language") or info.get("original_language") or "")).split("-")[0].lower() if isinstance(info, dict) else ""
        preferred = ""
        transcript_source = ""
        if source_language and source_language in subtitles:
            preferred = source_language
            transcript_source = "creator_subtitles"
        elif source_language and source_language in automatic:
            preferred = f"{source_language}-orig" if f"{source_language}-orig" in automatic else source_language
            transcript_source = "youtube_auto_captions"
        subtitle_path = None
        if preferred:
            matches = sorted(output_dir.glob(f"source.{preferred}*.json3"))
            if matches:
                subtitle_path = _json3_to_srt(matches[0])
                if transcript_source == "youtube_auto_captions" and not subtitle_path.stem.endswith("-orig"):
                    transcript_source = "youtube_auto_captions"
    return video_path, subtitle_path, transcript_source if subtitle_path else ""


def _json3_to_srt(json3_path: Path) -> Path:
    """Convert YouTube json3 word offsets into compact phrase events."""
    payload = json.loads(json3_path.read_text(encoding="utf-8-sig"))
    words: list[tuple[int, int, str]] = []
    for event in payload.get("events", []):
        segments = event.get("segs") or []
        base = int(event.get("tStartMs", 0))
        event_end = base + int(event.get("dDurationMs", 0))
        fragments = [(base + int(seg.get("tOffsetMs", 0)), str(seg.get("utf8", ""))) for seg in segments]
        for index, (start, fragment) in enumerate(fragments):
            text = fragment.strip()
            if not text:
                continue
            end = fragments[index + 1][0] if index + 1 < len(fragments) else event_end
            words.append((start, max(start + 1, end), text))
    grouped: list[tuple[int, int, str]] = []
    current: list[tuple[int, int, str]] = []
    for word in words:
        current.append(word)
        phrase = "".join(item[2] for item in current).strip()
        span = current[-1][1] - current[0][0]
        if span >= 2200 or len(phrase) >= 48:
            grouped.append((current[0][0], current[-1][1] + 100, phrase))
            current = []
    if current:
        grouped.append((current[0][0], current[-1][1] + 100, "".join(item[2] for item in current).strip()))
    output = json3_path.with_suffix(".srt")
    output.write_text("\n\n".join(
        f"{i}\n{_format_srt_time(start)} --> {_format_srt_time(end)}\n{text}"
        for i, (start, end, text) in enumerate(grouped, 1)
    ) + "\n", encoding="utf-8-sig")
    return output


def _time_ms(value: Any) -> int:
    if isinstance(value, (int, float)):
        return max(0, round(float(value) * 1000))
    text = str(value).strip().replace(",", ".")
    if ":" not in text:
        return max(0, round(float(text) * 1000))
    pieces = [float(piece) for piece in text.split(":")]
    seconds = 0.0
    for piece in pieces:
        seconds = seconds * 60 + piece
    return max(0, round(seconds * 1000))


async def _run_autoclip(video_path: Path, srt_path: Path, name: str) -> dict[str, Any]:
    """Run AutoClip's legacy selector with Gemini and return its selected source clips."""
    key = get_secret("GEMINI_API_KEY") or get_secret("API_GEMINI_API_KEY") or require_gemini_key()
    from google import genai
    model_client = genai.Client(api_key=key)
    model = get_gemini_model(model_client)
    model_client.close()
    os.environ["AUTOCLIP_API_KEY"] = key
    # MCP's stdio client inherits only a safe environment allowlist, so pass the
    # AutoClip provider key explicitly instead of assuming parent env inheritance.
    parameters = StdioServerParameters(
        command=_server_command(),
        cwd=PROJECT_DIR,
        env={"AUTOCLIP_API_KEY": key},
    )
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            version = _payload(await session.call_tool("get_version", arguments={}))
            print(f"[AUTOCLIP] Installed version: {version.get('version', 'unknown')}")
            started = _payload(await session.call_tool("start_clip_job", arguments={
                "video_path": str(video_path),
                "srt_path": str(srt_path),
                "name": name,
                "provider": "gemini",
                "model": model,
            }))
            project_id = str(started.get("project_id") or "")
            if not project_id:
                raise RuntimeError(started.get("error") or "AutoClip did not return a project ID.")
            print(f"[AUTOCLIP] Gemini is selecting moments in project {project_id}.")
            deadline = time.monotonic() + 4 * 60 * 60
            previous_progress = None
            poll_after = started.get("poll_after_sec", 10)
            while time.monotonic() < deadline:
                await asyncio.sleep(min(30, max(3, int(poll_after or 10))))
                status = _payload(await session.call_tool("get_job_status", arguments={"project_id": project_id}))
                poll_after = status.get("poll_after_sec", 10)
                state = str(status.get("status") or "unknown").lower()
                progress = status.get("progress", status.get("percent"))
                if progress != previous_progress:
                    print(f"[AUTOCLIP] {status.get('stage') or state}: {progress or 0}%")
                    previous_progress = progress
                if state in {"completed", "succeeded", "failed", "cancelled", "interrupted", "unknown"}:
                    break
            else:
                raise TimeoutError(f"AutoClip did not finish within four hours; project ID: {project_id}")
            if state not in {"completed", "succeeded"}:
                raise RuntimeError(status.get("error") or f"AutoClip ended with status '{state}'.")

            project = _payload(await session.call_tool("get_project", arguments={"project_id": project_id}))
            clips = project.get("clips", [])
            if not clips:
                raise RuntimeError("AutoClip finished without selecting any clips.")

            exports = []
            for clip in clips:
                clip_id = str(clip.get("id") or "")
                clip_path = Path(str(clip.get("file") or ""))
                if not clip_id or not clip_path.is_file():
                    raise RuntimeError(f"AutoClip did not leave a readable source clip for clip {clip_id or '(no id)'}.")
                exports.append({"clip": clip, "clean_video": clip_path})
            return {"project_id": project_id, "project": project, "exports": exports}


async def _get_autoclip_project(project_id: str) -> dict[str, Any]:
    """Load a completed AutoClip project so a failed export can resume without re-analysis."""
    parameters = StdioServerParameters(command=_server_command(), cwd=PROJECT_DIR)
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            project = _payload(await session.call_tool("get_project", arguments={"project_id": project_id}))
            if not project.get("ok"):
                raise RuntimeError(project.get("error") or f"AutoClip project {project_id} is unavailable.")
            return project


def _generate_from_url_unlocked(
    source_url: str,
    name: str,
    work_dir: Path | None = None,
    autoclip_project_id: str | None = None,
    selector: str = "transcript",
    # Default to 'none' (no burned-in subtitles on the video; transcript stays internal for selection & post copy)
    caption_engine: str = "none",
) -> dict[str, Any]:
    """Prepare trusted/cloud transcript, select clips, custom-render captions, and return posts."""
    require_gemini_key()
    parsed_host = re.sub(r"^www\.", "", source_url.split("//", 1)[-1].split("/", 1)[0])
    work_name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{_safe_name(parsed_host)}"
    work_dir = work_dir or (PROJECT_DIR / "automation" / "var" / "social_work" / work_name)
    work_dir.mkdir(parents=True, exist_ok=True)

    source_video = work_dir / "source" / "source.mp4"
    transcript_path = None
    transcript_source = "creator_subtitles"
    if not source_video.is_file():
        print("[SOURCE] Downloading the video and checking for creator-provided subtitles...")
        source_video, transcript_path, transcript_source = _download_source(source_url, work_dir / "source")
    else:
        print(f"[SOURCE] Resuming from downloaded video: {source_video}")
        for lang in ("ar", "en"):
            candidates = sorted((work_dir / "source").glob(f"source.{lang}*.srt"))
            if candidates:
                transcript_path = candidates[0]
                if "-orig" in transcript_path.stem or "-auto" in transcript_path.stem:
                    transcript_source = "youtube_auto_captions"
                break
    review_required = False
    review_reasons: list[str] = []
    if transcript_path is None:
        audio_path = work_dir / "source_audio.mp3"
        transcript_path = work_dir / "captions.srt"
        if not transcript_path.is_file():
            print("[CAPTIONS] No creator subtitles found; transcribing audio with Gemini free tier.")
            if not audio_path.is_file() or audio_path.stat().st_size == 0:
                extract_audio(source_video, audio_path)
            if transcribe_groq(audio_path, transcript_path):
                transcript_source = "groq_whisper_large_v3"
            else:
                transcribe_audio(audio_path, transcript_path)
                transcript_source = "gemini_transcription"
        else:
            transcript_source = "saved_machine_transcript"
        if caption_engine != "none":
            review_required = True
            review_reasons.append("Machine-generated captions must be checked against the source audio.")
    elif transcript_source == "youtube_auto_captions" and caption_engine != "none":
        review_required = True
        review_reasons.append("YouTube automatic captions must be checked against the source audio.")

    transcript_text = transcript_path.read_text(encoding="utf-8-sig")
    if caption_engine != "none":
        # Only gate on Arabic diacritics/Uthmani spelling when burning captions onto the video;
        # when caption_engine='none', the transcript is only used internally for clip selection and post copy.
        arabic_words = re.findall(r"[\u0600-\u06ff]+", transcript_text)
        has_unvocalized_arabic = any(not re.search(r"[\u064b-\u065f\u0670]", word) for word in arabic_words)
        if has_unvocalized_arabic:
            review_required = True
            review_reasons.append("Arabic captions need Uthmani spelling and full diacritics checked.")

    if selector == "transcript" and not autoclip_project_id:
        from .selector import select_clips
        cues = []
        for block in re.split(r"\n\s*\n", transcript_text.strip()):
            match = re.search(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})\s+-->.*\n([\s\S]+)", block)
            if not match:
                continue
            h, m, s, ms = map(int, match.groups()[:4])
            cues.append(f"[{h * 60 + m:02d}:{s:02d}] {' '.join(match.group(5).splitlines())}")
        candidates = select_clips("\n".join(cues), transcript_path, source_video,
                                  min_s=int(os.getenv("CLIP_MIN_S", "30")),
                                  max_s=int(os.getenv("CLIP_MAX_S", "120")))
        clips = [{"id": str(index), "start_time": float(item["start_s"]), "end_time": float(item["end_s"]),
                  "title": str(item["hook"]), "reason": str(item["reason"]), "score": item["score"]}
                 for index, item in enumerate(candidates, 1)]
        result = {"project_id": "transcript-" + hashlib.sha256(transcript_text.encode("utf-8")).hexdigest()[:12],
                  "project": {"clips": clips, "project_dir": ""},
                  "exports": [{"clip": clip, "clean_video": source_video, "trim_from_source": True} for clip in clips]}
    elif autoclip_project_id:
        project = asyncio.run(_get_autoclip_project(autoclip_project_id))
        exports = []
        for clip in project.get("clips", []):
            clip_path = Path(str(clip.get("file") or ""))
            if clip_path.is_file():
                exports.append({"clip": clip, "clean_video": clip_path})
        result = {"project_id": autoclip_project_id, "project": project, "exports": exports}
        if not exports:
            raise RuntimeError(f"AutoClip project {autoclip_project_id} contains no readable clips to resume.")
    else:
        result = asyncio.run(_run_autoclip(source_video, transcript_path, name))
    project_id = str(result["project_id"])
    clips = result["project"].get("clips", [])
    selection_method = "transcript_llm" if selector == "transcript" and not autoclip_project_id else "autoclip"
    project_dir = Path(str(result["project"].get("project_dir") or ""))
    selected_meta_path = project_dir / "metadata" / "clips_metadata.json"
    all_candidates_path = project_dir / "metadata" / "step3_all_scored.json"
    if selected_meta_path.is_file() and all_candidates_path.is_file():
        selected_meta = json.loads(selected_meta_path.read_text(encoding="utf-8"))
        used_fallback = bool(selected_meta) and any(
            item.get("selected_by") == "fallback" or item.get("score_source") == "fallback"
            for item in selected_meta if isinstance(item, dict)
        )
        if used_fallback:
            candidates = json.loads(all_candidates_path.read_text(encoding="utf-8"))
            selected_ids = select_clip_candidates(candidates)
            candidate_by_id = {str(item.get("id")): item for item in candidates if isinstance(item, dict)}
            clips = [candidate_by_id[clip_id] for clip_id in selected_ids]
            result["project"]["clips"] = clips
            result["exports"] = [
                {"clip": clip, "clean_video": source_video, "trim_from_source": True}
                for clip in clips
            ]
            selection_method = "gemini_batched_fallback"
            print("[AUTOCLIP] Its per-segment scorer hit the free-tier limit; Gemini ranked all candidates in one request.")

    clip_text = []
    for clip in clips:
        start_ms, end_ms = _time_ms(clip.get("start_time", 0)), _time_ms(clip.get("end_time", 0))
        rows = _clip_subtitles(transcript_path, start_ms, end_ms)
        clip_text.append({
            "id": str(clip.get("id")),
            "title": _clean_clip_title(clip.get("title") or clip.get("outline") or ""),
            "transcript": " ".join(row[2] for row in rows),
        })
    social_copy = generate_social_copy(clip_text)

    use_captions = caption_engine != "none"
    processed_dir = work_dir / ("captioned_clips" if use_captions else "vertical_clips")
    review_dir = work_dir / "captions_review"
    if use_captions:
        review_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[dict[str, Any]] = []
    source_word_times: list[dict[str, Any]] = []
    if use_captions:
        word_times_path = transcript_path.with_suffix(".words.json")
        json3_times_path = transcript_path.with_suffix(".json3")
        if word_times_path.is_file():
            source_word_times = json.loads(word_times_path.read_text(encoding="utf-8"))
        elif json3_times_path.is_file():
            from .remotion_captions import raw_words_from_json3
            source_word_times = raw_words_from_json3(json3_times_path)
    exports_by_id = {str(item["clip"].get("id")): item for item in result["exports"]}
    for clip in clips:
        clip_id = str(clip.get("id"))
        exported = exports_by_id.get(clip_id)
        if not exported:
            continue
        title = _clean_clip_title(clip.get("title") or clip.get("outline") or f"Clip {clip_id}")
        start_ms, end_ms = _time_ms(clip.get("start_time", 0)), _time_ms(clip.get("end_time", 0))
        final_video = processed_dir / f"{_safe_name(clip_id)}_{_safe_name(title)}.mp4"
        review_srt = review_dir / f"{_safe_name(clip_id)}_{_safe_name(title)}.srt"
        if use_captions:
            if not review_srt.exists():
                rows = _clip_subtitles(transcript_path, start_ms, end_ms)
                blocks = [f"{index}\n{_format_srt_time(start)} --> {_format_srt_time(end)}\n{text}"
                          for index, (start, end, text) in enumerate(rows, 1)]
                review_srt.write_text("\n\n".join(blocks) + "\n", encoding="utf-8-sig")
            review_word_times = review_srt.with_suffix(".words.json")
            if source_word_times and not review_word_times.exists():
                clip_words = [
                    {**word, "startMs": max(int(word["startMs"]), start_ms) - start_ms,
                     "endMs": min(int(word["endMs"]), end_ms) - start_ms}
                    for word in source_word_times
                    if int(word["endMs"]) > start_ms and int(word["startMs"]) < end_ms
                ]
                review_word_times.write_text(json.dumps(clip_words, ensure_ascii=False, indent=2), encoding="utf-8")
        render_captioned_clip(
            exported["clean_video"],
            review_srt if use_captions else None,
            start_ms,
            end_ms,
            final_video,
            trim_from_source=bool(exported.get("trim_from_source")),
            captions_are_local=True,
            engine=caption_engine,
        )
        text_by_platform = social_copy[clip_id]
        for strategy_id, platform in (("tiktok", "tiktok"),):
            outputs.append({
                "strategy_id": strategy_id,
                "clip_id": clip_id,
                "status": "completed",
                "video_path": str(final_video),
                "clean_video_path": str(exported["clean_video"]),
                "captions_review_path": str(review_srt) if use_captions else None,
                "clip_start_ms": start_ms,
                "clip_end_ms": end_ms,
                "trim_from_source": bool(exported.get("trim_from_source")),
                "cover_path": None,
                "post": {"title": title, "caption": text_by_platform[platform]},
            })

    if not outputs:
        raise RuntimeError("AutoClip did not produce TikTok platform clips.")
    return {
        "project_id": project_id,
        "source_url": source_url,
        "source_video_path": str(source_video),
        "transcript_path": str(transcript_path),
        "transcript_source": transcript_source,
        "caption_engine": caption_engine,
        "review_required": review_required,
        "review_reason": " ".join(review_reasons) if review_reasons else None,
        "selection_method": selection_method,
        "status": "completed",
        "outputs": outputs,
    }


def generate_from_url(
    source_url: str,
    name: str,
    work_dir: Path | None = None,
    autoclip_project_id: str | None = None,
    selector: str = "transcript",
    # Default to 'none' (no burned-in subtitles on the video; transcript stays internal for selection & post copy)
    caption_engine: str = "none",
) -> dict[str, Any]:
    """Hold a PID lock for the work directory while running the workflow."""
    host = re.sub(r"^www\.", "", source_url.split("//", 1)[-1].split("/", 1)[0])
    work_dir = work_dir or PROJECT_DIR / "automation" / "var" / "social_work" / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{_safe_name(host)}"
    work_dir.mkdir(parents=True, exist_ok=True)
    lock_path = work_dir / ".run.lock"
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            pid = int(lock_path.read_text(encoding="ascii").strip())
            os.kill(pid, 0)
        except (OSError, ValueError):
            lock_path.unlink(missing_ok=True)
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        else:
            raise RuntimeError(f"A run is already active for this work directory (PID {pid}).")
    os.write(fd, str(os.getpid()).encode("ascii"))
    os.close(fd)
    try:
        return _generate_from_url_unlocked(source_url, name, work_dir, autoclip_project_id, selector, caption_engine)
    finally:
        try:
            if int(lock_path.read_text(encoding="ascii").strip()) == os.getpid():
                lock_path.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
