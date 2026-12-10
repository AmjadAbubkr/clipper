# -*- coding: utf-8 -*-
"""Create AutoClip outputs from a supported link and schedule platform uploads."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import sys
import shutil as _shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

if __package__ in (None, ""):
    # Allow the documented direct invocation:
    #   python tools\social_automation\orchestrator.py --doctor
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "tools.social_automation"

from .publish_ledger import set_state, state_for, blocks_retry, mark_stale_attempts_ambiguous, reserved_slots as ledger_reserved_slots
from .scheduler import calculate_schedule_slots, configured_slots
from .timezones import get_zone

PROJECT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CLIPS_DIR = PROJECT_DIR / "deliverables" / "autoclip_fear_series"
PLATFORMS = ("tiktok",)
STRATEGY_TARGETS = {"tiktok": "tiktok"}


def _safe_component(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", value).strip(" ._")
    return value[:100] or "clip"


def _doctor() -> int:
    """Print one safe PASS/FAIL line for each local workflow prerequisite."""
    checks: list[tuple[str, bool]] = []
    warns: list[str] = []
    ffmpeg = _shutil.which("ffmpeg")
    ffprobe = _shutil.which("ffprobe")
    checks.extend((("ffmpeg present", bool(ffmpeg)), ("ffprobe present", bool(ffprobe))))
    build = subprocess.run([ffmpeg, "-buildconf"], capture_output=True, text=True, errors="replace") if ffmpeg else None
    checks.append(("FFmpeg libass + harfbuzz", bool(build and "--enable-libass" in build.stdout and "--enable-libharfbuzz" in build.stdout)))
    checks.append(("Amiri Quran font present", (PROJECT_DIR / "engine/neon/fonts/AmiriQuran-Regular.ttf").is_file()))
    ytdlp_present = bool(_shutil.which("yt-dlp"))
    if not ytdlp_present:
        ytdlp_present = subprocess.run([sys.executable, "-m", "yt_dlp", "--version"],
                                       capture_output=True).returncode == 0
    checks.append(("yt-dlp present", ytdlp_present))
    js_runtime = any(_shutil.which(name) for name in ("deno", "node", "bun"))
    checks.append(("JavaScript runtime present", js_runtime))
    node = subprocess.run([_shutil.which("node") or "node", "--version"], capture_output=True, text=True) if js_runtime else None
    try:
        node_ok = bool(node and node.returncode == 0 and int(node.stdout.strip().lstrip("v").split(".")[0]) >= 16)
    except ValueError:
        node_ok = False
    checks.append(("Node meets Remotion requirement (>=16)", node_ok))
    package_json = PROJECT_DIR / "tools/captions_remotion/package.json"
    versions_ok = False
    if package_json.is_file():
        packages = json.loads(package_json.read_text(encoding="utf-8"))
        deps = {**packages.get("dependencies", {}), **packages.get("devDependencies", {})}
        required = ("remotion", "@remotion/cli", "@remotion/captions")
        versions_ok = bool(deps.get("remotion")) and all(deps.get(name) == deps["remotion"] for name in required)
        remotion_dir = PROJECT_DIR / "tools/captions_remotion"
        cli = remotion_dir / "node_modules/@remotion/cli/remotion-cli.js"
        node_exe = _shutil.which("node")
        if cli.is_file() and node_exe:
            result = subprocess.run([node_exe, str(cli), "versions"], cwd=remotion_dir,
                                    capture_output=True, text=True, errors="replace")
            versions_ok = (versions_ok and result.returncode == 0
                           and f"On version: {deps['remotion']}" in result.stdout
                           and "All packages have the correct version." in result.stdout)
            for name in (*required, "react", "react-dom", "typescript"):
                package_file = remotion_dir / "node_modules" / name / "package.json"
                try:
                    installed_version = json.loads(package_file.read_text(encoding="utf-8"))["version"]
                except (OSError, KeyError, json.JSONDecodeError):
                    versions_ok = False
                    break
                if installed_version != deps.get(name):
                    versions_ok = False
                    break
        else:
            versions_ok = False
    if package_json.is_file():
        checks.append(("Remotion packages pinned to matching versions (versions command)", versions_ok))
        chrome_cache = PROJECT_DIR / "tools/captions_remotion/node_modules/.remotion"
        checks.append(("Remotion headless Chrome downloaded", chrome_cache.is_dir()
                       and any(chrome_cache.rglob("chrome-headless-shell.exe"))))
    else:
        warns.append("Remotion caption engine not shipped in Clipper (tools/captions_remotion missing): "
                     "--caption-engine remotion unavailable; the ass caption engine is unaffected")
    from .secrets_win import get_secret
    checks.append(("GEMINI_API_KEY present", bool(get_secret("GEMINI_API_KEY") or get_secret("API_GEMINI_API_KEY"))))
    checks.append(("GROQ_API_KEY present (optional)", True))
    free = shutil.disk_usage(PROJECT_DIR).free
    checks.append(("Free disk >= 5 GB", free >= 5 * 1024**3))
    from .timezones import available as zone_available
    checks.append(("Timezone data available (Africa/Lagos)", zone_available("Africa/Lagos")))
    stray = subprocess.run(["powershell", "-NoProfile", "-Command", "@(Get-Process ffmpeg -ErrorAction SilentlyContinue).Count"], capture_output=True, text=True)
    checks.append(("No stray ffmpeg.exe", stray.returncode == 0 and stray.stdout.strip() == "0"))
    print(f"PASS GROQ_API_KEY optional ({'present' if get_secret('GROQ_API_KEY') else 'not configured'})")
    try:
        sdk_present = importlib.util.find_spec("google.genai") is not None
    except Exception:
        sdk_present = False
    print(f"{'PASS' if sdk_present else 'WARN'} google-genai SDK "
          f"({'present' if sdk_present else 'missing: caption copy generation needs the AutoClip Python'})")
    for w in warns:
        print(f"WARN {w}")
    for label, passed in checks:
        print(f"{'PASS' if passed else 'FAIL'} {label}")
    return 0 if all(passed for _, passed in checks) else 1


def _post_text(post: object) -> str:
    if isinstance(post, str):
        return post.strip()
    if not isinstance(post, dict):
        return ""
    caption = post.get("caption") or post.get("description") or post.get("text") or ""
    hashtags = post.get("hashtags") or []
    if isinstance(hashtags, str):
        tags = hashtags
    elif isinstance(hashtags, list):
        tags = " ".join(str(tag) if str(tag).startswith("#") else f"#{tag}" for tag in hashtags)
    else:
        tags = ""
    return "\n\n".join(part for part in (str(caption).strip(), tags.strip()) if part)


def create_autoclip_run(
    source_url: str,
    work_dir: Path | None = None,
    autoclip_project_id: str | None = None,
    selector: str = "transcript",
    platforms: tuple[str, ...] = PLATFORMS,
    # Default caption engine is 'none' (clean 1080x1920 vertical cuts with no burned-in subtitles);
    # 'ass' (fast FFmpeg libass) and 'remotion' (animated React captions) remain available as opt-in flags.
    caption_engine: str = "none",
) -> Path:
    """Use AutoClip to select moments, then store custom-captioned platform clips."""
    from .autoclip_client import generate_from_url
    parsed = urlparse(source_url)
    source_name = _safe_component(parsed.hostname or "video")
    result = generate_from_url(
        source_url,
        f"{source_name}-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
        work_dir=work_dir,
        autoclip_project_id=autoclip_project_id,
        selector=selector,
        caption_engine=caption_engine,
    )

    project_id = str(result.get("project_id") or "")
    if not project_id:
        raise RuntimeError("AutoClip finished without returning its project ID.")
    run_dir = PROJECT_DIR / "deliverables" / "autoclip_runs" / _safe_component(project_id)
    if run_dir.exists():
        raise FileExistsError(f"Refusing to overwrite preserved AutoClip run: {run_dir}")
    clips_dir = run_dir / "clips"
    posts_dir = run_dir / "posts"
    copied: list[dict[str, object]] = []
    counts = {platform: 0 for platform in PLATFORMS}

    for output in result.get("outputs", []):
        if not isinstance(output, dict):
            continue
        platform = STRATEGY_TARGETS.get(str(output.get("strategy_id", "")).lower())
        source_path = Path(str(output.get("video_path") or ""))
        if platform not in platforms or output.get("status") != "completed" or not source_path.is_file():
            continue

        counts[platform] += 1
        title = str((output.get("post") or {}).get("title") or source_path.stem) if isinstance(output.get("post"), dict) else source_path.stem
        filename = f"{counts[platform]:02d}_{_safe_component(title)}{source_path.suffix.lower()}"
        target_video = clips_dir / platform / filename
        target_post = posts_dir / platform / f"{Path(filename).stem}.txt"
        target_metadata = posts_dir / platform / f"{Path(filename).stem}.json"
        target_video.parent.mkdir(parents=True, exist_ok=True)
        target_post.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, target_video)
        target_post.write_text(_post_text(output.get("post")), encoding="utf-8")
        target_metadata.write_text(json.dumps({"title": title}, ensure_ascii=False, indent=2), encoding="utf-8")
        clean_video_path = Path(str(output.get("clean_video_path") or ""))
        saved_clean_path = None
        if output.get("trim_from_source"):
            saved_clean_path = run_dir / "inputs" / "source.mp4"
        elif clean_video_path.is_file():
            saved_clean_path = run_dir / "clean_clips" / platform / filename
            saved_clean_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(clean_video_path, saved_clean_path)
        copied.append({
            "platform": platform,
            "strategy_id": output.get("strategy_id"),
            "clip_id": output.get("clip_id"),
            "title": title,
            "video_path": str(target_video),
            "post_path": str(target_post),
            "clean_video_path": str(saved_clean_path) if saved_clean_path else None,
            "clip_start_ms": output.get("clip_start_ms"),
            "clip_end_ms": output.get("clip_end_ms"),
            "trim_from_source": bool(output.get("trim_from_source")),
            "cover_path": output.get("cover_path"),
        })
        review_source = Path(str(output.get("captions_review_path") or ""))
        if review_source.is_file():
            review_target = run_dir / "captions_review" / f"{target_video.stem}.srt"
            review_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(review_source, review_target)
            for companion in ("quran_review.json", "QURAN_SUSPECT.md"):
                companion_source = review_source.parent / companion
                if companion_source.is_file():
                    shutil.copy2(companion_source, review_target.parent / companion)

    if not copied:
        raise RuntimeError("AutoClip completed without a TikTok video file. Check its project status and outputs.")

    run_dir.mkdir(parents=True, exist_ok=True)
    inputs_dir = run_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    source_video = Path(str(result.get("source_video_path") or ""))
    transcript_path = Path(str(result.get("transcript_path") or ""))
    if source_video.is_file():
        shutil.copy2(source_video, inputs_dir / source_video.name)
    if transcript_path.is_file():
        shutil.copy2(transcript_path, inputs_dir / "transcript.srt")

    run_record = {
        "project_id": project_id,
        "source_url": source_url,
        "transcript_source": result.get("transcript_source"),
        "caption_engine": result.get("caption_engine", caption_engine),
        "selection_method": result.get("selection_method"),
        "review_required": bool(result.get("review_required")),
        "review_reason": result.get("review_reason"),
        "transcript_sha256": hashlib.sha256((inputs_dir / "transcript.srt").read_bytes()).hexdigest() if (inputs_dir / "transcript.srt").is_file() else None,
        "status": result.get("status"),
        "outputs": copied,
    }
    (run_dir / "00_AUTOCLIP_RUN.json").write_text(json.dumps(run_record, ensure_ascii=False, indent=2), encoding="utf-8")
    if "fallback" in str(run_record.get("selection_method", "")).lower():
        (run_dir / "SELECTION_DEGRADED.md").write_text(
            "# Clip selection degraded\n\nAutoClip used fallback selection. Review these moments before scheduling; an explicit --accept-fallback-selection is required.\n",
            encoding="utf-8",
        )
    if result.get("review_required"):
        (run_dir / "REVIEW_REQUIRED.md").write_text(
            "# Caption review required\n\n"
            "Compare `inputs/transcript.srt` with the source audio and check Arabic Uthmani spelling/diacritics before scheduling. "
            "If you correct the transcript, "
            "the workflow will re-render the video captions from that file before it schedules.\n\n"
            f"Reason: {result.get('review_reason') or 'The transcript has not been verified.'}\n",
            encoding="utf-8",
        )
    print(f"[AUTOCLIP] Copied {len(copied)} platform outputs to {run_dir}")
    return run_dir


def _normalize_title(value: str) -> str:
    return re.sub(r"\W+", "", value, flags=re.UNICODE).casefold()


def _load_clip_metadata(clips_dir: Path) -> dict[str, dict[str, object]]:
    path = clips_dir / "metadata" / "clips_metadata.json"
    if not path.is_file():
        return {}
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(items, list):
        return {}
    lookup = {}
    for item in items:
        if isinstance(item, dict):
            for field in ("title", "generated_title"):
                if item.get(field):
                    lookup[_normalize_title(str(item[field]))] = item
    return lookup


def _post_for_clip(clips_dir: Path, platform: str, video_path: Path, metadata: dict[str, dict[str, object]]) -> tuple[str, str]:
    item = metadata.get(_normalize_title(video_path.stem), {})
    title = str(item.get("generated_title") or item.get("title") or video_path.stem)
    platform_post = clips_dir / "posts" / platform / f"{video_path.stem}.txt"
    exact_post = clips_dir / "posts" / f"{video_path.stem}.txt"
    post_path = platform_post if platform_post.is_file() else exact_post
    if not post_path.is_file() and item.get("id") is not None:
        matches = sorted((clips_dir / "posts").glob(f"{int(item['id']):02d}*.txt"))
        if len(matches) == 1:
            post_path = matches[0]
    title_metadata = post_path.with_suffix(".json")
    if title_metadata.is_file():
        try:
            title_data = json.loads(title_metadata.read_text(encoding="utf-8"))
            title = str(title_data.get("title") or title)
        except (OSError, json.JSONDecodeError, AttributeError):
            pass
    caption = post_path.read_text(encoding="utf-8") if post_path.is_file() else ""
    return title, caption


def _markdown_cell(value: object) -> str:
    return str(value or "").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def _caption_approval_hash(clips_dir: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted((clips_dir / "captions_review").glob("*.srt")):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    quran_review = clips_dir / "captions_review" / "quran_review.json"
    if quran_review.is_file():
        digest.update(quran_review.read_bytes())
    return digest.hexdigest()


def _write_report(clips_dir: Path, timezone_str: str, posts_per_day: int, report_rows: list[dict[str, object]]) -> Path:
    report_file = clips_dir / "00_SCHEDULED_REPORT.md"
    lines = [
        "# Social Media Scheduling Execution Report",
        f"- **Date Executed**: {datetime.now(get_zone(timezone_str)).strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Timezone**: {timezone_str}",
        f"- **Maximum posts per day per platform**: {posts_per_day}",
        "",
        "| # | Platform | Clip Title | Scheduled Date/Time | Status | Error / confirmation | Screenshot |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in report_rows:
        screenshot = f"`{row['screenshot']}`" if row.get("screenshot") else ""
        lines.append(
            f"| {row['order']} | {row['platform']} | **{_markdown_cell(row['title'])}** | `{row['schedule']}` | "
            f"{row['status']} | {_markdown_cell(row.get('error'))} | {screenshot} |"
        )
    report_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_file


def _rerender_reviewed_captions(clips_dir: Path, caption_engine: str = "ass") -> None:
    """Burn the reviewed transcript into the clean clips before any uploads start."""
    if caption_engine == "none":
        raise RuntimeError("Cannot burn reviewed captions when --caption-engine is none; pass --caption-engine ass or remotion.")
    record_path = clips_dir / "00_AUTOCLIP_RUN.json"
    transcript_path = clips_dir / "inputs" / "transcript.srt"
    if not record_path.is_file() or not transcript_path.is_file():
        raise RuntimeError("Reviewed captions cannot be rebuilt: run metadata or inputs/transcript.srt is missing.")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    transcript_hash = _caption_approval_hash(clips_dir)
    recorded_hash = record.get("reviewed_transcript_sha256") or record.get("reviewed_caption_files_sha256")
    if recorded_hash == transcript_hash:
        print("[CAPTIONS] This exact transcript has already been rendered and reviewed.")
        return

    from .caption_renderer import _clip_subtitles, render_captioned_clip
    transcript_changed = record.get("transcript_sha256") != transcript_hash
    regenerated_copy = None
    if transcript_changed:
        from .cloud_captions import generate_social_copy

        clip_inputs: dict[str, dict[str, str]] = {}
        for item in record.get("outputs", []):
            clip_id = str(item.get("clip_id") or "")
            if not clip_id or clip_id in clip_inputs:
                continue
            rows = _clip_subtitles(transcript_path, int(item["clip_start_ms"]), int(item["clip_end_ms"]))
            clip_inputs[clip_id] = {
                "id": clip_id,
                "title": str(item.get("title") or ""),
                "transcript": " ".join(row[2] for row in rows),
            }
        regenerated_copy = generate_social_copy(list(clip_inputs.values()))

    root = clips_dir.resolve()
    outputs = record.get("outputs", [])
    if not outputs:
        raise RuntimeError("Reviewed captions cannot be rebuilt: no clip metadata was saved.")
    for item in outputs:
        clean_path = Path(str(item.get("clean_video_path") or "")).resolve()
        video_path = Path(str(item.get("video_path") or "")).resolve()
        if not clean_path.is_relative_to(root) or not video_path.is_relative_to(root):
            raise RuntimeError("Saved clip paths must stay inside this AutoClip run folder.")
        reviewed_srt = clips_dir / "captions_review" / f"{video_path.stem}.srt"
        if not reviewed_srt.is_file():
            raise RuntimeError(f"Human-editable caption file is missing: {reviewed_srt}")
        render_captioned_clip(clean_path, reviewed_srt, int(item["clip_start_ms"]), int(item["clip_end_ms"]),
                              video_path, trim_from_source=bool(item.get("trim_from_source")),
                              captions_are_local=True, engine=caption_engine)
        if regenerated_copy is not None:
            clip_text = regenerated_copy.get(str(item.get("clip_id") or ""), {})
            platform = str(item.get("platform") or "")
            post_path = Path(str(item.get("post_path") or "")).resolve()
            if post_path.is_relative_to(root) and platform in clip_text:
                post_path.write_text(clip_text[platform], encoding="utf-8")
        print(f"[CAPTIONS] Re-rendered reviewed captions: {video_path.name}")

    record["reviewed_transcript_sha256"] = transcript_hash
    record["reviewed_caption_files_sha256"] = transcript_hash
    record["captions_reviewed_at"] = datetime.now().isoformat(timespec="seconds")
    record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def process_existing_clips(
    clips_dir: Path,
    posts_per_day: int = 2,
    timezone_str: str = "Africa/Lagos",
    headless: bool = False,
    dry_run: bool = False,
    captions_reviewed: bool = False,
    accept_fallback_selection: bool = False,
    unattended: bool = False,
    platforms: tuple[str, ...] = PLATFORMS,
    # Default caption engine is 'none' (clean 1080x1920 vertical cuts with no burned-in subtitles);
    # 'ass' (fast FFmpeg libass) and 'remotion' (animated React captions) remain available as opt-in flags.
    caption_engine: str = "none",
) -> Path | None:
    """Plan and schedule clips; platform subfolders target only that platform."""
    slots = configured_slots()
    if not 1 <= posts_per_day <= len(slots):
        raise ValueError(f"posts-per-day must be between 1 and {len(slots)}.")
    get_zone(timezone_str)
    mark_stale_attempts_ambiguous()
    clips_folder = clips_dir / "clips"
    if not clips_folder.is_dir():
        print(f"[ERROR] Clips directory not found: {clips_folder}")
        return None

    review_flag = clips_dir / "REVIEW_REQUIRED.md"
    approval_path = clips_dir / "review_approved.json"
    approval_valid = False
    if approval_path.is_file():
        try:
            approval = json.loads(approval_path.read_text(encoding="utf-8"))
            approval_valid = approval.get("caption_sha256") == _caption_approval_hash(clips_dir)
        except (OSError, json.JSONDecodeError):
            approval_valid = False
    if review_flag.is_file() and (not captions_reviewed or not approval_valid):
        print(f"[BLOCKED] Caption review is required before scheduling: {review_flag}")
        print("Edit captions_review/*.srt, then explicitly approve them. Any edit invalidates approval.")
        return None
    run_record_path = clips_dir / "00_AUTOCLIP_RUN.json"
    if run_record_path.is_file():
        run_record = json.loads(run_record_path.read_text(encoding="utf-8"))
        if "fallback" in str(run_record.get("selection_method", "")).lower() and not accept_fallback_selection:
            degraded_path = clips_dir / "SELECTION_DEGRADED.md"
            if not degraded_path.exists():
                degraded_path.write_text(
                    "# Clip selection degraded\n\nAutoClip marked its selection as fallback. Review the selected moments. "
                    "Scheduling requires an explicit --accept-fallback-selection choice.\n",
                    encoding="utf-8",
                )
            print(f"[BLOCKED] Degraded selection: {degraded_path}. Pass --accept-fallback-selection only after review.")
            return None
    if review_flag.is_file() and captions_reviewed:
        _rerender_reviewed_captions(clips_dir, caption_engine)

    metadata = _load_clip_metadata(clips_dir)
    records: dict[str, list[dict[str, object]]] = {platform: [] for platform in platforms}
    for platform in platforms:
        platform_folder = clips_folder / platform
        files = sorted(platform_folder.glob("*.mp4")) if platform_folder.is_dir() else []
        for video_path in files:
            title, caption = _post_for_clip(clips_dir, platform, video_path, metadata)
            records[platform].append({"title": title, "video_path": video_path, "caption": caption})

    root_videos = sorted(clips_folder.glob("*.mp4"))
    for video_path in root_videos:
        title, caption = _post_for_clip(clips_dir, "", video_path, metadata)
        for platform in platforms:
            records[platform].append({"title": title, "video_path": video_path, "caption": caption})

    if not any(records.values()):
        print(f"[ERROR] No .mp4 clips found in {clips_folder} or its platform folders.")
        return None

    slots = slots[:posts_per_day]
    plans: dict[str, list[dict[str, object]]] = {}
    for platform, clips in records.items():
        plans[platform] = calculate_schedule_slots(clips, slots=slots, timezone_str=timezone_str,
                                                   reserved_slots=ledger_reserved_slots(platform, timezone_str)) if clips else []
    total = sum(len(items) for items in plans.values())
    print("=" * 60)
    print("AutoClip Social Media Scheduling Orchestrator")
    print(f"Target Directory: {clips_dir}")
    print(f"Timezone: {timezone_str} | Maximum {posts_per_day} posts/day/platform")
    print(f"Found {total} platform uploads across {sum(bool(items) for items in plans.values())} target(s).")
    print("=" * 60)

    report_rows: list[dict[str, object]] = []
    sequence = 0
    for platform, plan in plans.items():
        for item in plan:
            sequence += 1
            schedule = f"{item['scheduled_date_str']} {item['scheduled_time_str']}"
            print(f"  {platform}: {item['title']} -> {schedule}")
            item["report_order"] = sequence
            item["report_schedule"] = schedule

    if dry_run:
        print("[DRY RUN] Schedule computed; no browser actions or uploads were performed.")
        return None

    from .browser import get_browser_context, verify_social_login
    from .tiktok_publisher import publish_or_schedule_tiktok
    print("\n[BROWSER] Opening the TikTok browser profile...")
    with get_browser_context(headless=headless) as context:
        login_state = verify_social_login(context)
        for platform, plan in plans.items():
            if not plan:
                continue
            if not login_state.get(platform):
                reason = f"{platform.title()} is not signed in on the dedicated social profile. Run 1_LOGIN_SETUP.bat."
                for item in plan:
                    report_rows.append({
                        "order": item["report_order"], "platform": platform, "title": item["title"],
                        "schedule": item["report_schedule"], "status": "blocked", "error": reason,
                    })
                print(f"[BLOCKED] {reason}")
                continue

            publisher = publish_or_schedule_tiktok
            for item in plan:
                video_path = Path(item["video_path"])
                prior = state_for(video_path, "tiktok")
                if blocks_retry(prior):
                    print("[BLOCKED] Check TikTok Studio > Content > Scheduled manually before retrying this clip.")
                    continue
                local_dt = datetime.strptime(str(item["report_schedule"]), "%Y-%m-%d %H:%M").replace(tzinfo=get_zone(timezone_str))
                utc_dt = local_dt.astimezone(timezone.utc).isoformat()
                set_state(video_path, "tiktok", "planned", schedule_utc=utc_dt, schedule_lagos=str(item["report_schedule"]), caption=str(item["caption"]))
                set_state(video_path, "tiktok", "attempting", schedule_utc=utc_dt, schedule_lagos=str(item["report_schedule"]), caption=str(item["caption"]))
                result = publisher(
                    context, video_path, str(item["title"]), str(item["caption"]),
                    schedule_dt_str=str(item["report_schedule"]),
                    unattended=unattended,
                )
                ledger_state = result.get("status", "failed")
                if ledger_state not in {"scheduled_verified", "scheduled_unverified", "ambiguous"}:
                    ledger_state = "failed"
                set_state(video_path, "tiktok", ledger_state, schedule_utc=utc_dt, schedule_lagos=str(item["report_schedule"]), caption=str(item["caption"]), screenshot_path=result.get("screenshot"))
                print(f"[{platform.upper()}] {ledger_state}: {result.get('error') or 'proof saved'}")
                report_rows.append({
                    "order": item["report_order"], "platform": platform, "title": item["title"],
                    "schedule": item["report_schedule"], "status": result.get("status", "failed"),
                    "error": result.get("error"), "screenshot": result.get("screenshot"),
                })

    report_file = _write_report(clips_dir, timezone_str, posts_per_day, report_rows)
    print(f"\n[COMPLETE] Execution report: {report_file}")
    return report_file


def main() -> None:
    parser = argparse.ArgumentParser(description="Select, caption, and schedule TikTok clips")
    parser.add_argument("--doctor", action="store_true", help="Check local workflow prerequisites")
    parser.add_argument("--login", "--login-setup", dest="login_setup", action="store_true", help="Sign in to TikTok in the dedicated headed browser profile")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--clips-dir", default=str(DEFAULT_CLIPS_DIR), help="Existing deliverables folder")
    source.add_argument("--url", help="HTTPS YouTube or Bilibili link for AutoClip to select and render")
    parser.add_argument("--resume-work-dir", help="Resume a downloaded source/audio work directory after transcription failure")
    parser.add_argument("--resume-autoclip-project-id", help="Reuse a completed AutoClip project without rerunning analysis")
    parser.add_argument("--posts-per-day", type=int, default=2, help="Maximum posts per day per platform (1 or 2)")
    parser.add_argument("--timezone", default="Africa/Lagos", help="IANA scheduling timezone")
    parser.add_argument("--platform", choices=PLATFORMS, action="append", help="TikTok only")
    parser.add_argument("--headless", action="store_true", help="Use headless Chrome after sign-in is saved")
    parser.add_argument("--dry-run", action="store_true", help="Compute schedule without opening Chrome or uploading")
    parser.add_argument("--captions-reviewed", action="store_true", help="Confirm a generated transcript was checked against its source audio")
    parser.add_argument("--accept-fallback-selection", action="store_true", help="Explicitly accept degraded AutoClip selection")
    parser.add_argument("--approve-captions", action="store_true", help="Approve current caption files after human review")
    parser.add_argument("--unattended", action="store_true", help="Skip the supervised confirmation before Schedule")
    parser.add_argument("--selector", choices=("transcript", "autoclip"), default="transcript")
    # Default caption engine set to 'none' (no burned-in subtitles); pass 'ass' or 'remotion' to burn captions
    parser.add_argument("--caption-engine", choices=("none", "ass", "remotion"), default="none")
    args = parser.parse_args()

    if args.doctor:
        raise SystemExit(_doctor())

    if args.approve_captions:
        approval_root = Path(args.clips_dir)
        approval_file = approval_root / "review_approved.json"
        if not list((approval_root / "captions_review").glob("*.srt")):
            parser.error("No captions_review/*.srt files found to approve.")
        approval_file.write_text(json.dumps({"caption_sha256": _caption_approval_hash(approval_root),
                                             "approved_at_utc": datetime.now(timezone.utc).isoformat()}, indent=2), encoding="utf-8")
        print(f"[CAPTIONS] Approval saved for current SRT files: {approval_file}")
        return

    if args.login_setup:
        from .browser import run_login_setup
        raise SystemExit(0 if run_login_setup() else 2)

    if args.url and args.captions_reviewed:
        parser.error("--captions-reviewed can only be used with --clips-dir after reviewing a completed run.")
    if args.resume_work_dir and not args.url:
        parser.error("--resume-work-dir requires --url.")
    if args.resume_autoclip_project_id and (not args.url or not args.resume_work_dir):
        parser.error("--resume-autoclip-project-id requires both --url and --resume-work-dir.")

    clips_dir = Path(args.clips_dir)
    if args.url:
        print("[AUTOCLIP] Starting link-to-clips workflow. This may take a while; progress is printed below.")
        work_dir = Path(args.resume_work_dir) if args.resume_work_dir else None
        clips_dir = create_autoclip_run(
            args.url,
            work_dir=work_dir,
            autoclip_project_id=args.resume_autoclip_project_id,
            selector=args.selector,
            caption_engine=args.caption_engine,
        )
    report = process_existing_clips(
        clips_dir=clips_dir,
        posts_per_day=args.posts_per_day,
        timezone_str=args.timezone,
        headless=args.headless,
        dry_run=args.dry_run,
        captions_reviewed=args.captions_reviewed,
        accept_fallback_selection=args.accept_fallback_selection,
        unattended=args.unattended,
        platforms=tuple(args.platform or PLATFORMS),
        caption_engine=args.caption_engine,
    )
    if report and report.is_file():
        report_text = report.read_text(encoding="utf-8")
        if "scheduled_verified" not in report_text or "scheduled_unverified" in report_text or "failed" in report_text:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
