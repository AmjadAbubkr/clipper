# automation/

Clipper's own automation code (written for this project, AGPL-3.0). This is
separate from the vendored NeonClipping engine in `engine/neon/`.

## social_automation/

Scheduling and publishing suite that grew alongside Clipper:

- `orchestrator.py` — end-to-end run: source → moments → captions → publish kits/print-ready outputs. Start with `--doctor` to check the environment.
- `selector.py`, `caption_renderer.py`, `cloud_captions.py` — moment selection and caption rendering helpers (including Groq/Gemini cloud transcription options).
- `autoclip_client.py` — optional integration with a **locally installed AutoClip app** over MCP (`AUTOCLIP_MCP_COMMAND` env var, or `autoclip-mcp` beside the current Python / on PATH). AutoClip itself is external — never redistributed here.
- `instagram_publisher.py`, `tiktok_publisher.py`, `scheduler.py`, `publish_ledger.py` — posting and scheduling.
- `secrets_win.py` — Windows credential-store access for API keys (keys are never committed; see root `.gitignore`).
- `quran_guard.py`, `remotion_captions.py`, `remotion_renderer.py` — caption safety checks and Remotion-based animated caption rendering.

Run:

```powershell
python -m automation.social_automation.orchestrator --doctor
```

Some features (cloud caption copy, the AutoClip environment) need an
interpreter with extra packages such as `google-genai`; the doctor check says
what is missing instead of failing silently. Per-user config such as
`tiktok_config.json` is git-ignored — copy the shape you need locally.

Adaptation notes for the monorepo move are tracked in
[`../docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) (M4 milestone: verify the
suite imports/runs from its new home and wire publishing into the desktop UI).
