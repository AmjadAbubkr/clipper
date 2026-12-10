# Clipper

**drop a link. get vertical clips.** captions on or off, your style — clipping starts right away, no cap. free, local, open-source (AGPL-3.0).

clipper hunts down the best moments in a long video (youtube / twitch / kick link or a local mp4), transcribes speech on your machine, and renders ready-to-post 9:16 clips with burned-in captions. arabic is a first-class citizen here: arabic captions render as clean full lines in a readable font — no scrambled word order, fr.

## quick start (windows, engine today)

you'll need: **Python 3.10–3.13** (3.14+ is not supported yet — some packages have no wheels), **FFmpeg** on PATH, and internet for the first install. that's it.

```powershell
git clone https://github.com/AmjadAbubkr/clipper.git
cd clipper\engine\neon
.\run.ps1
```

first run = clipper creates its own `.venv`, installs the packages (give it a few minutes), then opens the simple UI at <http://127.0.0.1:8770/simple>:

1. drop a video link
2. pick **captions on/off** + a caption style (clean, karaoke, hormozi, bold, boxed, tiktok)
3. pick the language (العربية / auto / english) + how many clips
4. hit **cook my clips** — watch it work, preview, download the mp4s

want the one-click version? [`engine/neon/install.ps1`](engine/neon/install.ps1) installs python/ffmpeg if missing, drops a desktop shortcut, and starts the app. (upstream hinglish installer messages are getting the clipper rewrite too — see docs/ARCHITECTURE.md.)

more ways in, same engine:

- **advanced studio** — <http://127.0.0.1:8770/> (full neonclipping ui: editor, live clipping, library)
- **phone view** — set `NEONCLIPPING_LAN=1` in the environment, open the printed `http://<your-lan-ip>:8770/m` on a phone on the same wi-fi, and punch in the PIN from the pc console. your phone is the remote; the pc does all the heavy lifting.

## desktop app

a native windows desktop app (tauri shell + python engine sidecar) is cooking in [`apps/desktop/`](apps/desktop/) — one clean window, same paste-a-link flow, zero browser. status + roadmap: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## repository layout

| Path | What |
|---|---|
| `engine/neon/` | clipping engine (vendored from [NeonClipping](https://github.com/iamajmeena/neonclipping), AGPL-3.0, with clipper's arabic/captions fixes — see [NOTICE](NOTICE)). fastapi server on port 8770. |
| `automation/social_automation/` | scheduling + publishing suite: clip selection/caption helpers, instagram/tiktok publishers, and an mcp client for the optional external [AutoClip](https://github.com/iamajmeena/neonclipping) app. |
| `apps/desktop/` | tauri desktop shell (windows first). first compiled build exists (release exe + NSIS installer in `src-tauri/target/release/` after a build). |
| `docs/ARCHITECTURE.md` | how the pieces fit together, decisions, roadmap, known limitations. |

## development

```powershell
cd engine\neon
.venv\Scripts\python.exe -m unittest discover -s tests   # engine test suite
```

## license

AGPL-3.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE). clipper is built on neonclipping by ajay k meena; if clipper saves you time, consider starring the [upstream project](https://github.com/iamajmeena/neonclipping) too.
