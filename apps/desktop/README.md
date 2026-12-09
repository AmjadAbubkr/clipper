# Clipper desktop (Tauri shell)

Windows-first native shell around the Python engine. The shell launches
`engine/neon/app.py` as a sidecar on port 8770 and shows the engine's
one-card UI (`/simple`) in its window.

> **Status: M2 built and launch-verified (2026-12-09).** `tauri build`
> produces `clipper.exe` (8.5MB) and an NSIS installer
> (`Clipper_0.1.0_x64-setup.exe`, 7.6MB). Launch test: the window spawns
> the engine sidecar, `/healthz` and `/simple` serve 200, and no orphan
> process survives shutdown. Caveat for other machines: the sidecar finds
> Python via the engine's `.venv` or PATH `python` — embedding a private
> Python for end users (no prerequisites) is milestone M3.

## Prerequisites

- [Rust](https://www.rustup.rs/) (install via rustup; no admin needed)
- Node.js 18+
- Python 3.10–3.13 + FFmpeg for the engine sidecar (the engine installer/launcher handles the Python environment)
- Microsoft Edge WebView2 runtime (preinstalled on Windows 10/11)

## Build / run

```powershell
cd apps\desktop
npm install
npm run tauri icon <path-to-1024x1024.png>   # one-time: generates icons/
npm run dev                                  # launches shell + engine sidecar (devUrl = /simple)
npm run build                                # NSIS installer for Windows
```

## How it fits together

- `src/index.html` — loading page: polls `http://127.0.0.1:8770/healthz`,
  then redirects the window to `/simple`.
- `src-tauri/src/lib.rs` — spawns the engine (`engine/neon/.venv` Python if
  present, else `python` on PATH) with `NEONCLIPPING_NO_AUTOUPDATE=1`;
  resolves the engine from bundled resources in release builds (dev-checkout
  and exe-adjacent fallbacks included); kills the engine process on app exit.
- `tauri.conf.json` — window, bundle resources (`engine/neon`), NSIS target.
  M3 will trim the bundled resources (exclude tests/docs/updater cruft) and
  decide the final Python packaging (embedded venv vs. PyInstaller) so
  end users never see a terminal.
