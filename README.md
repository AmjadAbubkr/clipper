# Clipper

**Paste a link. Get vertical clips.** Captions on or off, your style — clipping starts immediately. Free, local, open-source (AGPL-3.0).

Clipper finds the best moments in a long video (YouTube / Twitch / Kick link or a local MP4), transcribes speech locally, and renders ready-to-post 9:16 clips with burned-in captions. Arabic is a first-class citizen: Arabic captions render as clean full lines in a readable font (no scrambled word order).

## Quick start (Windows, engine today)

You need: **Python 3.10–3.13** (3.14+ is not supported yet — some packages have no wheels), **FFmpeg** on PATH, and an internet connection for the first install.

```powershell
git clone https://github.com/AmjadAbubkr/clipper.git
cd clipper\engine\neon
.\run.ps1
```

The first run creates a private `.venv` and installs packages (a few minutes), then opens the simple UI at <http://127.0.0.1:8770/simple>:

1. Paste a video link
2. Choose **Captions: On/Off** and a caption style (Clean, Karaoke, Hormozi, Bold, Boxed, TikTok)
3. Pick the language (العربية / Auto / English) and how many clips
4. Press **Make clips** — watch progress, preview, and download the MP4s

Prefer one-click setup? [`engine/neon/install.ps1`](engine/neon/install.ps1) installs Python/FFmpeg if missing, creates a Desktop shortcut, and starts the app. (Upstream Hinglish installer messages are being rewritten for Clipper — see docs/ARCHITECTURE.md.)

More interfaces, same engine:

- **Advanced studio** — <http://127.0.0.1:8770/> (full NeonClipping UI: editor, live clipping, library)
- **Phone view** — start with `NEONCLIPPING_LAN=1` in the environment, then open the printed `http://<your-lan-ip>:8770/m` on a phone on the same Wi-Fi and enter the PIN shown in the PC console. The phone is a remote control/viewer; the PC does all the work.

## Desktop app

A native Windows desktop app (Tauri shell + the Python engine as a sidecar) is under construction in [`apps/desktop/`](apps/desktop/) — one clean window with the same paste-link flow, no browser. Status and roadmap: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Repository layout

| Path | What |
|---|---|
| `engine/neon/` | Clipping engine (vendored from [NeonClipping](https://github.com/iamajmeena/neonclipping), AGPL-3.0, with Clipper's Arabic/captions fixes — see [NOTICE](NOTICE)). FastAPI server on port 8770. |
| `automation/social_automation/` | Scheduling & publishing suite: clip selection/caption helpers, Instagram/TikTok publishers, and an MCP client for the optional external [AutoClip](https://github.com/iamajmeena/neonclipping) app. |
| `apps/desktop/` | Tauri desktop shell (Windows first). Scaffold — first compiled build is the next milestone. |
| `docs/ARCHITECTURE.md` | How the pieces fit together, decisions, roadmap, known limitations. |

## Development

```powershell
cd engine\neon
.venv\Scripts\python.exe -m unittest discover -s tests   # engine test suite
```

## License

AGPL-3.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE). Clipper is based on NeonClipping by Ajay K Meena; if Clipper saves you time, consider starring the [upstream project](https://github.com/iamajmeena/neonclipping) too.
