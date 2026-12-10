# Clipper architecture

Status: **M1+M2 landed** (public repo + engine + simple UI + first compiled
Windows desktop build). The shell compiles, launches its engine sidecar, and
passes a launch test; embedding Python for end-user machines is M3.

## The product idea

Paste a link → choose captions on/off + style → the app immediately starts
clipping. One window, no dashboard archaeology. The advanced studio and phone
remote remain available for power users, but they are not the front door.

## Components

```
┌──────────────────────────── Desktop (Windows, Tauri) ───────────────────────────┐
│  apps/desktop  (Rust shell)                                                      │
│    └─ spawns sidecar:  engine/neon/.venv python app.py   (port 8770)             │
│    └─ window loads ──►  http://127.0.0.1:8770/simple                             │
└─────────────────────────────────────────────────────────────────────────────────┘
                                          │
┌──────────────────────────── Engine (Python, FastAPI) ───────────────────────────┐
│  engine/neon/app.py  ── vendored NeonClipping + Clipper patches (AGPL-3.0)       │
│    GET  /simple            one-card UI: link + captions toggle/style + make      │
│    GET  /                  advanced studio (upstream UI)                         │
│    GET  /m                 phone remote (LAN mode + PIN; PC does the work)       │
│    POST /make              link/local → moments → transcribe → render job        │
│    GET  /make/{job}        poll progress + finished clips                        │
│    GET  /media/{id}        stream finished MP4                                   │
│    GET  /text/{id}/srt|ass sidecar captions                                      │
│    GET  /library           finished clips                                        │
│  Pipeline: yt-dlp download → audio-first moment finding → Whisper (local) →      │
│            ASS caption burn-in (ffmpeg/libass) → 9:16 MP4                        │
└─────────────────────────────────────────────────────────────────────────────────┘
                                          │
┌──────────────────────────── Automation (Python package) ────────────────────────┐
│  automation/social_automation/  (Clipper's own code)                             │
│    orchestrator → selector / caption helpers → publish kits + IG/TikTok posting  │
│    autoclip_client → OPTIONAL external AutoClip app via MCP (not redistributed)  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

## Key decisions

- **New product repo, not a fork.** Clipper bundles the NeonClipping engine
  (vendored, credited in NOTICE), Clipper's own automation suite, and the
  desktop shell. Upstream history lives in the NeonClipping repo; Clipper
  keeps upstream's LICENSE/NOTICE inside `engine/neon/`.
- **AGPL-3.0 everywhere.** The engine is AGPL; Clipper as a combined work is
  distributed under AGPL-3.0 with full source. Free/open-source product.
- **Tauri + Python sidecar, Windows first.** Small native shell; the proven
  Python engine stays the brain. macOS/Linux after Windows installer works.
- **Arabic captions are clean-only.** Highlight/karaoke styles scramble RTL
  word order in libass. Arabic → one clean full line (Tahoma 92, or Amiri
  Quran 140 for vocalised text). Measured on rendered frames; see engine
  tests `tests/test_arabic_captions.py`.
- **Captions-off is a first-class `/make` option** (`"captions": false` →
  export skips caption burn-in; proven end-to-end, 0 ASS events).

## Milestones

- **M1 — repo + engine + simple UI (done).** Public repo; vendored patched
  engine; `social_automation` copied in; `/simple` one-card UI; phone link
  card; `run.ps1` Python 3.10–3.13 selection; installers retargeted.
- **M2 — Tauri shell compiles and launches the sidecar (done 2026-12-09).**
  Rust 1.100.1 + MSVC 14.44 (VS Build Tools installed on D: — C: had <6GB
  free); generated icon (`make_icon.py` → `tauri icon`); Tauri 2.13 build
  produced `clipper.exe` (8.5MB) and NSIS installer
  `Clipper_0.1.0_x64-setup.exe` (7.6MB). Launch test: the window spawns the
  engine, `/healthz` + `/simple` serve 200, and shutdown leaves no orphan
  process (test used tree-kill; the compiled `RunEvent::ExitRequested` kill
  path is in `lib.rs`). Caveat: sidecar Python today resolves via engine
  `.venv` or PATH `python` (developer machines) — fully embedded Python is M3.
- **M3 — Windows installer.** Bundle engine + Python sidecar (PyInstaller or
  embedded venv), NSIS via Tauri. Replace upstream Hinglish installer copy
  with Clipper copy; test a clean-machine install.
- **M4 — automation wiring.** Verify `automation.social_automation` imports
  and `--doctor` passes from the repo root; fix `PROJECT_DIR`-style path
  assumptions; surface publish actions in the desktop UI.
- **M5 — AutoClip MCP.** Verify `autoclip_client.py` against a locally
  installed AutoClip from a clean clone; offer it as an optional moment
  engine in the UI. AutoClip is never redistributed.
- **M6 — polish.** First-run wizard (FFmpeg/Python checks), auto-update
  strategy (Clipper's own, not upstream's — launchers set
  `NEONCLIPPING_NO_AUTOUPDATE=1`), macOS/Linux shells.

## Known limitations / TODOs (honest list)

- `install.sh` was retargeted to the monorepo layout but not re-tested
  end-to-end on macOS/Linux (Windows-first product).
- `install.ps1` copy is still upstream Hinglish (functional, but rewrite in M3).
- Engine auto-updater (`updater.py`) still points at upstream; disabled via
  `NEONCLIPPING_NO_AUTOUPDATE=1` in Clipper launchers. Remove/replace in M6.
- The `/simple` page polls job status every 2.5s and derives its step
  checklist/progress from engine stage strings (the engine's numeric
  progress sits at a fixed value during transcription, so it is not shown);
  WebSockets would be nicer later.
- Caption position follows the engine's talking-head layout (blur-band
  collage), not a creator-customisable template. Templates are a later axis.
- Local Whisper on CPU is minutes-scale for long files (GPU-accelerated
  builds are optional extras in the installer).
- Desktop shell is not single-instance yet: launching twice opens two
  windows (the second engine exits on the port conflict; its loading page
  still finds the first engine). Deferred from the navigation UX fix: it
  needs the `tauri-plugin-single-instance` crate (a new dependency) plus a
  rebuild/launch-test cycle, and the consequence is benign. Add in M3.
- Footer "advanced studio" / "phone view" links on `/simple` do not navigate
  the app window: inside Tauri they POST to the engine's allowlisted
  `POST /open` (`/`, `/m`, `/simple` only), which opens the page in the
  system default browser via stdlib `webbrowser`; in a plain browser the
  links keep `target="_blank"`. (The Tauri opener plugin was rejected for
  this: engine-served pages have no Tauri JS bridge without
  `withGlobalTauri`, plus new Rust/npm dependencies.) `/m` and `/` link
  back to `/simple`, and `/simple` reattaches to the newest `/make` job on
  load via `GET /simple/active` (running jobs resume polling; jobs that
  finished within the last hour render their clips).
- Closing the app window mid-job still stops the engine with no warning
  dialog (a real close-request confirm needs a dialog plugin + an engine
  state probe from Rust; deferred). `/simple` shows a "keep Clipper open
  while this cooks" hint in its working-status area meanwhile.
- External links inside the upstream advanced studio (`index.html`:
  GitHub/Instagram/donate targets, already `target="_blank"`) are not
  rewritten (upstream file, inventory only); their behaviour inside the
  Tauri webview is unverified.
- Engine serves CORS for local origins only (`tauri://localhost`,
  localhost) so the desktop loading page can poll `/healthz` from the
  webview; do not widen this to `*` (the engine binds beyond localhost in
  phone/LAN mode, where the PIN gate is the protection).
