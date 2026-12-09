# TikTok clip workflow

This workflow creates vertical clips from a public YouTube video, uses a hosted Gemini model for transcript-based clip selection and descriptions, renders clean `1080x1920` vertical clips by default (with optional burned-in Arabic captions via `--caption-engine ass|remotion`), then prepares TikTok Studio scheduling. It does not call local AI models or paid APIs. TikTok Studio automation is fragile because its page controls and limits can change; uploads default to a human review before the final Schedule click.

## Setup and readiness

Install `yt-dlp`, Node or Deno (a JavaScript runtime is required by current yt-dlp YouTube extraction), FFmpeg with libass and harfbuzz, and the Google GenAI Python package in the workflow environment. Put `GEMINI_API_KEY` in the process environment, the project root `.env`, or the current user's `HKCU\Environment`. The key is never printed. `GROQ_API_KEY` is optional.

Run the doctor before a workflow:

```powershell
python -m tools.social_automation.orchestrator --doctor
```

It checks FFmpeg/ffprobe, libass/harfbuzz, the Amiri Quran font, yt-dlp and a JS runtime, key presence only, free disk, timezone data, Remotion package/Chrome readiness, the Google GenAI SDK, and stray FFmpeg processes. Any required failure exits non-zero. It can be run through the module or the script directly:

```powershell
python automation\social_automation\orchestrator.py --doctor
```

The SDK line is informational (`WARN`, not a failure): this repository's own `python` may not have `google-genai` installed, while the AutoClip environment does. Caption copy generation and the interactive entry points must use the interpreter that has it:

```powershell
<path-to-your-autoclip-mcp-venv>\Scripts\python.exe -m automation.social_automation.orchestrator --doctor
```

Point your launcher scripts at that interpreter. Running the orchestrator with a bare `python` that lacks `google-genai` will fail at the caption-copy step with an explicit message, not silently.

Timezone lookups use `zoneinfo`, which needs the free `tzdata` package on Windows. `automation\social_automation\timezones.py` falls back to a fixed UTC+1 offset for Africa/Lagos when `tzdata` is missing, so scheduling does not fail with an opaque error.

### Animated captions with Remotion

License checked 2026-11-29 before the first Remotion render: the user confirmed **individual use**. Remotion's current license FAQ says individuals may use the free license, including commercial work. See [Remotion License FAQ](https://www.remotion.dev/docs/license/faq) and [terms](https://www.remotion.dev/docs/terms). This is the recorded basis for using the free license; re-check if the organization or team size changes.

Caption rendering defaults to `none` (clean `1080x1920` vertical crop/scale with no burned-in subtitles, skipping the video caption review gate while still using the transcript internally for clip selection and TikTok post copy). Opt into burned-in captions with `--caption-engine ass` (fast FFmpeg libass) or `--caption-engine remotion` (local Remotion project in `tools\captions_remotion`, with `remotion`, `@remotion/cli`, and `@remotion/captions` pinned to 4.0.547; React/React DOM 19.3.1; TypeScript 7.0.2). Amiri Quran is loaded from the existing project font; no network font request is made. The source video is staged by a local hard link into Remotion's public directory. The CLI receives props as a JSON file, never inline JSON. Output is supervised, probed, and atomically promoted. Styles are `highlight` (default), `pop`, and `box`; caption words are not rewritten. SRT word timings are evenly distributed within each cue, so compare word timing with audio during human review.

Before production renders, check three still frames with the sample phrase and render a short sample. Remotion runs at roughly half the CPU core count. A long clip that exceeds `REMOTION_MAX_RENDER_MINUTES` (default 15) should be benchmarked before rendering. No cloud rendering or local transcription model is used.

### Measured render performance (this machine)

The 30-second benchmark render (`automation\var\remotion_sample\benchmark_30s.mp4`) took **669 s wall clock**, of which **517 s** was the `remotion render` call. Output probed as H.264/AAC, 1080x1920, 24 fps, 30.016 s. That is about **17 s of render per second of clip** on a 4-core CPU.

Consequences, given the default 15-minute ceiling:

| Clip length | Estimated render | Within 15 min |
|---|---|---|
| 30 s | ~8.6 min | yes |
| 50 s | ~14.4 min | yes (edge) |
| 90 s | ~26 min | no |
| 180 s | ~52 min | no |

Clips longer than roughly 50 s are refused by the render gate with a message pointing at `--caption-engine ass`. The existing run's clips are 94-183 s, so the ASS path (or a higher `REMOTION_MAX_RENDER_MINUTES`) is required for them. This is a machine-speed limit, not a correctness limit; no cloud rendering is used.

### Layout constants

`SAFE_BOTTOM_PX` is 200 and `SAFE_SIDE_PX` is 80. rules.md §3.1 puts the subtitle zone at Y 1550-1760 with a target of Y 1650-1720 on a 1920-tall canvas, so a two-line block with a 200 px bottom padding lands inside it. The `box` caption style draws a rounded background, which conflicts with rules.md's "no background boxes/pills" rule; it is implemented because it was requested, but `highlight` is the default and `box` should not be used for Quranic or lecture captions without an explicit decision to override that rule.

## Select and review clips

The default selector uses a text-only Gemini call over timestamped transcript cues. It does not upload video to Gemini. The legacy AutoClip path remains available for recovery:

```powershell
python -m tools.social_automation.orchestrator --url "https://www.youtube.com/watch?v=..."
python -m tools.social_automation.orchestrator --url "https://www.youtube.com/watch?v=..." --selector autoclip
```

Choose the caption renderer with `--caption-engine none|ass|remotion`; the default is `none` (no burned-in subtitles).

When using `--caption-engine ass` or `--caption-engine remotion`, machine transcripts remain unverified and create `REVIEW_REQUIRED.md`. Edit the per-clip files under `captions_review\*.srt`, compare every line with the audio, then record approval:

```powershell
python -m tools.social_automation.orchestrator --clips-dir "D:\video production project\deliverables\autoclip_runs\PROJECT_ID" --approve-captions
python -m tools.social_automation.orchestrator --clips-dir "D:\video production project\deliverables\autoclip_runs\PROJECT_ID" --captions-reviewed
```

Approval stores the hash of the final caption files and a UTC timestamp. Editing any caption invalidates that hash. `--captions-reviewed` alone is not approval. AutoClip fallback selection writes `SELECTION_DEGRADED.md`; scheduling refuses until the operator explicitly adds `--accept-fallback-selection`.

Selection defaults to 30–120 seconds (`CLIP_MIN_S` / `CLIP_MAX_S`), with three clips retained. Change the target range through those environment variables when needed.

## TikTok scheduling

Create a headed, persistent TikTok profile and sign in manually:

```powershell
python -m tools.social_automation.orchestrator --login-setup
```

After caption approval, scheduling is supervised by default. The workflow fills the form and saves a screenshot; a human presses Enter before the final Schedule click. `--unattended` skips that pause. The ledger in `automation\var\publish_ledger.sqlite` keys records by final MP4 SHA-256 and platform. It writes `attempting` before the click. A stale attempt becomes `ambiguous` and blocks retry until the operator checks **TikTok Studio > Content > Scheduled**. `scheduled_verified` requires a matching caption/time in that view and a saved screenshot. An unconfirmed upload is reported as “not confirmed.”

Slots default to 12:30 and 18:30 Africa/Lagos. TikTok UI behavior, scheduler windows, timezone labels, and character limits can change; the workflow must stop when the page cannot confirm the requested state.

## Model limits

Google does not publish stable free-tier request counts; check the actual project quota in AI Studio. Third-party reports from Sep–Nov 2026 cite roughly 20 requests/day for current Flash models and roughly 500/day for Flash-Lite. These figures are **unverified, check AI Studio**. Groq Whisper limits (reported as 20 requests/minute, 2,000/day, 7,200 audio seconds/hour, 28,800 audio seconds/day, and 25 MB per file) are **unverified, check Groq console** before relying on them. Groq signup must not require a card to be used. The workflow has no paid-service fallback.

TikTok Studio browser automation is fragile: selectors, scheduling limits, login flows, timezone labels, and preview layout can change. The workflow keeps a human confirmation before Schedule by default and requires a matching scheduled-list entry plus screenshot before reporting `scheduled_verified`.

## Command reference

| Flag | Effect |
|---|---|
| `--doctor` | Print one PASS/FAIL line per prerequisite; non-zero exit on any FAIL |
| `--url <link>` | Download and process a new video |
| `--clips-dir <path>` | Work on an existing deliverables folder |
| `--selector transcript\|autoclip` | Text-only transcript selector (default) or legacy AutoClip recovery |
| `--caption-engine none\|ass\|remotion` | Clean vertical clips with no burned-in subtitles (`none`, default), fast libass (`ass`), or animated Remotion (`remotion`) |
| `--approve-captions` | Record the SHA-256 of the current caption files in `review_approved.json` |
| `--captions-reviewed` | Honored only while the approval hash still matches the caption files |
| `--accept-fallback-selection` | Allow scheduling despite degraded AutoClip selection |
| `--login` / `--login-setup` | Open the dedicated headed TikTok profile for manual sign-in |
| `--dry-run` | Compute the schedule without opening Chrome or uploading |
| `--unattended` | Skip the supervised Enter confirmation before the Schedule click |
| `--headless` | Use headless Chrome after sign-in is saved |
| `--platform tiktok` | TikTok only; Instagram paths are not part of this workflow |
| `--posts-per-day`, `--timezone` | Slot count and IANA timezone for scheduling |

## Which files are render sources

`clean_clips\<platform>\*.mp4` are the caption-free cuts and are the only valid render source. `clips\<platform>\*.mp4` are finished, captioned deliverables; re-rendering from them would burn a second caption layer. The existing run's `clips\tiktok` files already contain burned-in captions, which is why the renderer always reads `clean_video_path` from `00_AUTOCLIP_RUN.json`.
