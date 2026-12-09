# -*- coding: utf-8 -*-
"""Cloud transcription and post-copy generation using the Gemini free tier."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .secrets_win import get_secret
from .ffmpeg_runner import run_ffmpeg

def get_gemini_model(client) -> str:
    configured = os.environ.get("GEMINI_MODEL", "").strip()
    if configured:
        return configured
    names = [str(getattr(item, "name", "")).removeprefix("models/") for item in client.models.list()]
    model = next((name for name in names if "flash-lite" in name.lower()), "")
    if not model:
        raise RuntimeError("ListModels returned no Flash-Lite variant; set GEMINI_MODEL explicitly.")
    return model


def _generate_content(client, *, model: str, **kwargs):
    """Retry transient per-minute quota responses, but stop for daily quota."""
    for attempt in range(4):
        try:
            return client.models.generate_content(model=model, **kwargs)
        except Exception as error:
            message = str(error).lower()
            if "429" not in message and "resource_exhausted" not in message and "quota" not in message:
                raise
            if "per day" in message or "per_day" in message or "daily" in message:
                raise RuntimeError("daily quota reached, resets midnight Pacific") from error
            response = getattr(error, "response", None)
            headers = getattr(response, "headers", {}) or {}
            retry_after = headers.get("retry-after") or headers.get("Retry-After")
            if attempt == 3:
                raise RuntimeError("Gemini per-minute quota retry limit reached.") from error
            if retry_after:
                time.sleep(max(0, float(retry_after)))
            else:
                raise RuntimeError("Gemini returned 429 without Retry-After; retry stopped safely.") from error


def require_gemini_key() -> str:
    key = get_secret("GEMINI_API_KEY") or get_secret("API_GEMINI_API_KEY") or ""
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Add a Gemini API key from Google AI Studio; "
            "the workflow has no local-model or paid-model fallback."
        )
    return key


def _ffmpeg_path() -> str:
    try:
        from backend.services.publish_export import get_ffmpeg_path

        return str(get_ffmpeg_path())
    except Exception:
        from shutil import which

        path = which("ffmpeg")
        if not path:
            raise RuntimeError("FFmpeg is required to extract audio and render captions.")
        return path


def extract_audio(video_path: Path, audio_path: Path) -> None:
    """Extract a small mono audio track; all transcription remains in Gemini."""
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        _ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
        str(audio_path),
    ]
    duration = _audio_duration_ms(video_path) if video_path.suffix.lower() in {".mp3", ".wav"} else _video_duration_seconds(video_path)
    run_ffmpeg(command[1:-1], audio_path, duration, require_av=False)


def _video_duration_seconds(video_path: Path) -> float:
    result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                             "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    return float(result.stdout.strip())


def transcribe_groq(audio_path: Path, srt_path: Path) -> bool:
    """Use hosted Whisper only when a Groq key is already configured."""
    key = get_secret("GROQ_API_KEY")
    if not key:
        return False
    try:
        from groq import Groq
    except ImportError as error:
        raise RuntimeError("GROQ_API_KEY is set but the hosted Groq SDK is unavailable.") from error
    client = Groq(api_key=key)
    duration_ms = _audio_duration_ms(audio_path)
    rows: list[dict[str, Any]] = []
    word_records: list[dict[str, Any]] = []
    chunk_ms = 8 * 60 * 1000  # 16 kHz mono PCM remains below the 20 MB upload target.
    with tempfile.TemporaryDirectory(prefix="groq-audio-") as temp_dir:
        for index, start_ms in enumerate(range(0, duration_ms, chunk_ms), 1):
            length_ms = min(chunk_ms, duration_ms - start_ms)
            chunk = Path(temp_dir) / f"chunk_{index:03d}.wav"
            run_ffmpeg(["-i", str(audio_path), "-ss", f"{start_ms / 1000:.3f}", "-t", f"{length_ms / 1000:.3f}",
                        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"],
                       chunk, length_ms / 1000, require_av=False)
            if chunk.stat().st_size >= 20 * 1024 * 1024:
                raise RuntimeError("Groq audio chunk reached 20 MB; refusing to upload it.")
            with chunk.open("rb") as audio_file:
                result = client.audio.transcriptions.create(
                    file=audio_file, model="whisper-large-v3", response_format="verbose_json",
                    timestamp_granularities=["word", "segment"],
                )
            words = getattr(result, "words", None) or []
            if not words:
                raise RuntimeError("Groq returned no word timestamps; refusing unverified caption timing.")
            current = []
            cue_start = None
            cue_end = None
            for word in words:
                start = int(float(word.start) * 1000) + start_ms
                end = int(float(word.end) * 1000) + start_ms
                word_records.append({"text": str(word.word), "startMs": start, "endMs": end,
                                     "confidence": getattr(word, "probability", None)})
                current.append(str(word.word).strip())
                cue_start = start if cue_start is None else cue_start
                cue_end = end
                if end - cue_start >= 2600 or len(" ".join(current)) >= 56:
                    rows.append({"start_ms": cue_start, "end_ms": max(cue_end, cue_start + 800), "text": " ".join(current)})
                    current, cue_start, cue_end = [], None, None
            if current and cue_start is not None:
                rows.append({"start_ms": cue_start, "end_ms": max(int(cue_end), cue_start + 800), "text": " ".join(current)})
    rows.sort(key=lambda row: (row["start_ms"], row["end_ms"]))
    blocks = [f"{i}\n{_format_srt_time(r['start_ms'])} --> {_format_srt_time(r['end_ms'])}\n{r['text']}" for i, r in enumerate(rows, 1)]
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8-sig")
    srt_path.with_suffix(".words.json").write_text(
        json.dumps(word_records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return True


def _response_json(response: Any) -> dict[str, Any]:
    text = getattr(response, "text", None)
    if not text:
        raise RuntimeError("Gemini returned an empty response; no captions were created.")
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    try:
        parsed, _ = json.JSONDecoder().raw_decode(text.lstrip())
    except json.JSONDecodeError as error:
        raise RuntimeError("Gemini returned invalid caption JSON; nothing was published.") from error
    if not isinstance(parsed, dict):
        raise RuntimeError("Gemini returned an unexpected caption format.")
    return parsed


def _format_srt_time(milliseconds: int) -> str:
    milliseconds = max(0, milliseconds)
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _audio_duration_ms(audio_path: Path) -> int:
    try:
        from backend.utils.ffmpeg_utils import get_ffprobe_path
        probe = subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
        )
        return round(float(probe.stdout.strip()) * 1000)
    except Exception as error:
        raise RuntimeError("Could not read the extracted audio duration for cloud transcription.") from error


def _parse_segment_response(response: Any, chunk_duration_ms: int) -> list[dict[str, Any]]:
    data = _response_json(response)
    segments = data.get("segments")
    if data.get("coverage_complete") is not True or data.get("uncertain") or not isinstance(segments, list):
        raise RuntimeError("Gemini marked this audio segment incomplete or uncertain.")
    rows: list[dict[str, Any]] = []
    for item in segments:
        if not isinstance(item, dict):
            raise RuntimeError("Gemini returned a malformed caption segment.")
        try:
            start_ms, end_ms = int(item["start_ms"]), int(item["end_ms"])
            phrase = str(item["text"]).strip()
        except (KeyError, TypeError, ValueError) as error:
            raise RuntimeError("Gemini returned a caption without valid timestamps and text.") from error
        if not phrase or re.search(r"\[(?:unclear|inaudible)\]", phrase, re.IGNORECASE):
            raise RuntimeError("Gemini marked a word unclear; no video was published.")
        if start_ms < 0 or end_ms <= start_ms or start_ms > chunk_duration_ms + 1000 or end_ms > chunk_duration_ms + 5000:
            raise RuntimeError("Gemini returned invalid subtitle timing; no video was published.")
        rows.append({"start_ms": start_ms, "end_ms": end_ms, "text": phrase})
    if not rows:
        raise RuntimeError("Gemini did not return valid SRT cues; no video was published.")
    rows.sort(key=lambda row: (row["start_ms"], row["end_ms"]))
    return rows


def transcribe_audio(audio_path: Path, srt_path: Path) -> list[dict[str, Any]]:
    """Transcribe a whole audio file in one hosted Gemini generation request."""
    key = require_gemini_key()
    try:
        from google import genai
        from google.genai import types
    except ImportError as error:
        raise RuntimeError("The AutoClip Python environment is missing Google's genai SDK.") from error

    duration_ms = _audio_duration_ms(audio_path)
    client = genai.Client(api_key=key)
    model = get_gemini_model(client)
    uploaded = None
    try:
        uploaded = client.files.upload(file=str(audio_path))
        prompt = """Transcribe this audio verbatim in the language(s) spoken. Preserve every spoken word in order. Do not translate, summarize, correct, or invent wording. Do not reconstruct or add Quranic words, diacritics, verse markers, or religious references not clearly supported by the audio.
Return short phrase-sized segments of 2 to 6 words with accurate audio-relative millisecond timestamps. Keep each phrase concise (about 30 visible characters). If any words are unclear or you cannot cover the whole audio, set coverage_complete to false and describe the uncertainty. Do not split words.
"""
        segment_schema = types.Schema(type=types.Type.OBJECT, properties={
            "start_ms": types.Schema(type=types.Type.INTEGER),
            "end_ms": types.Schema(type=types.Type.INTEGER),
            "text": types.Schema(type=types.Type.STRING),
        }, required=["start_ms", "end_ms", "text"])
        response_schema = types.Schema(type=types.Type.OBJECT, properties={
            "coverage_complete": types.Schema(type=types.Type.BOOLEAN),
            "uncertain": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
            "segments": types.Schema(type=types.Type.ARRAY, items=segment_schema),
        }, required=["coverage_complete", "uncertain", "segments"])
        response = _generate_content(client, model=model, contents=[uploaded, prompt],
            config=types.GenerateContentConfig(response_mime_type="application/json",
                response_schema=response_schema, temperature=0, max_output_tokens=65536))
        rows = _parse_segment_response(response, duration_ms)
    except Exception as error:
        if isinstance(error, RuntimeError):
            raise
        raise RuntimeError(f"Gemini transcription failed: {str(error)[:500]}") from error
    finally:
        if uploaded is not None and getattr(uploaded, "name", None):
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass
        try:
            client.close()
        except Exception:
            pass

    rows.sort(key=lambda row: (row["start_ms"], row["end_ms"]))
    previous_end = -1
    for row in rows:
        if row["start_ms"] < previous_end:
            raise RuntimeError("Gemini returned overlapping timestamps; no video was published.")
        previous_end = row["end_ms"]
    blocks = [
        f"{index}\n{_format_srt_time(row['start_ms'])} --> {_format_srt_time(row['end_ms'])}\n{row['text']}"
        for index, row in enumerate(rows, 1)
    ]

    srt_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8-sig")
    return rows


def generate_social_copy(clips: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """Create concise platform copy from verified clip text, without inventing quotes."""
    key = require_gemini_key()
    try:
        from google import genai
        from google.genai import types
    except ImportError as error:
        raise RuntimeError("The AutoClip Python environment is missing Google's genai SDK.") from error

    prompt_data = [
        {"id": str(c["id"]), "title": str(c.get("title") or ""), "transcript": str(c.get("transcript") or "")}
        for c in clips
    ]
    prompt = """Write a TikTok description for each clip.
Use the same language as each clip. Keep descriptions clear and natural, and do not repeat or quote transcript wording, Quranic text, or unverified speech. Do not invent facts, religious rulings, verse citations, or claims. Use at most 5 relevant hashtags.
Return JSON only: {"clips":[{"id":"...","tiktok":"..."}]}
Input clips:\n""" + json.dumps(prompt_data, ensure_ascii=False)

    client = genai.Client(api_key=key)
    model = get_gemini_model(client)
    try:
        response = _generate_content(client,
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2),
        )
        data = _response_json(response)
    except Exception as error:
        message = str(error)
        if "429" in message or "quota" in message.lower() or "resource_exhausted" in message.lower():
            raise RuntimeError("Gemini free-tier quota is exhausted. No paid fallback was attempted.") from error
        if isinstance(error, RuntimeError):
            raise
        raise RuntimeError(f"Gemini social-copy generation failed: {message[:500]}") from error
    finally:
        try:
            client.close()
        except Exception:
            pass

    result: dict[str, dict[str, str]] = {}
    for item in data.get("clips", []):
        if isinstance(item, dict) and item.get("id") is not None:
            result[str(item["id"])] = {
                "tiktok": str(item.get("tiktok") or "").strip(),
            }
    missing = {str(c["id"]) for c in clips} - set(result)
    if missing:
        raise RuntimeError("Gemini did not return post text for every clip; nothing was published.")
    return result


def select_clip_candidates(candidates: list[dict[str, Any]], count: int = 3) -> list[str]:
    """Rank AutoClip fallback segments in one Gemini request to stay under free RPM limits."""
    key = require_gemini_key()
    try:
        from google import genai
        from google.genai import types
    except ImportError as error:
        raise RuntimeError("The AutoClip Python environment is missing Google's genai SDK.") from error

    compact = [
        {
            "id": str(item.get("id") or ""),
            "title": re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", str(item.get("outline") or item.get("title") or "")).strip(),
            "start_time": str(item.get("start_time") or ""),
            "end_time": str(item.get("end_time") or ""),
            "transcript": " ".join(str(part) for part in item.get("content", []))[:1800],
        }
        for item in candidates
    ]
    prompt = (
        f"Choose exactly {count} candidate segments for standalone Arabic TikTok clips from this lecture. "
        "Select across the whole source, not just the earliest segments. Prefer a clear hook, a complete thought, "
        "specific story or useful takeaway, and little dependence on missing context. Avoid introductions, repetition, "
        "and segments whose transcript is too unclear. Use only the supplied candidate IDs; do not invent facts or "
        "religious claims. Return only the selected IDs, ordered strongest first.\nCandidates:\n"
        + json.dumps(compact, ensure_ascii=False)
    )
    schema = types.Schema(
        type=types.Type.OBJECT,
        properties={"clip_ids": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING))},
        required=["clip_ids"],
    )
    client = genai.Client(api_key=key)
    model = get_gemini_model(client)
    try:
        response = _generate_content(client,
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0,
                max_output_tokens=512,
            ),
        )
        ids = _response_json(response).get("clip_ids")
    except Exception as error:
        message = str(error)
        if "429" in message or "quota" in message.lower() or "resource_exhausted" in message.lower():
            raise RuntimeError("Gemini free-tier quota is exhausted; no paid fallback was attempted.") from error
        if isinstance(error, RuntimeError):
            raise
        raise RuntimeError(f"Gemini highlight selection failed: {message[:500]}") from error
    finally:
        try:
            client.close()
        except Exception:
            pass

    available = {str(item.get("id")) for item in candidates}
    if not isinstance(ids, list) or len(ids) != count or len(set(map(str, ids))) != count:
        raise RuntimeError("Gemini did not return the requested number of distinct clip IDs.")
    selected = [str(item) for item in ids]
    if any(item not in available for item in selected):
        raise RuntimeError("Gemini returned an unknown clip ID; refusing to render guessed moments.")
    return selected
