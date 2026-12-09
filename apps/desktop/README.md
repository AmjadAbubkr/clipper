# Clipper desktop (Tauri shell)

Windows-first native shell around the Python engine. The shell launches
`engine/neon/app.py` as a sidecar on port 8770 and shows the engine's
one-card UI (`/simple`) in its window.

> **Status: scaffold — not yet compiled.** This shell was written before a
> Rust toolchain was available on the development machine, so the first
> `tauri build` is milestone M2 (see `../../docs/ARCHITECTURE.md`). Expect
> small fixes on first compile; the engine side has no such caveat — it is
> the tested NeonClipping-derived server.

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
  present, else `python`) with `NEONCLIPPING_NO_AUTOUPDATE=1`. M2 TODOs in
  that file: kill the child on app exit, resolve the bundled-resources
  engine path in release builds.
- `tauri.conf.json` — window, bundle resources (`engine/neon`), NSIS target.
  M3 will trim the bundled resources (exclude tests/docs/updater cruft) and
  decide the final Python packaging (embedded venv vs. PyInstaller) so
  end users never see a terminal.
