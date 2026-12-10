# Clipper voice

How Clipper talks. Short version: Gen Z internet casual — short, punchy,
lowercase-friendly, light slang, mean but kind. Clarity always wins over
cringe: if a line needs slang in every word to sound Gen Z, rewrite it
simpler instead.

This doc is the source of truth for new copy. If you change a user-facing
string, update the before→after table below in the same commit.

## Do

- **Headings, buttons, status lines, empty states: full voice welcome.**
  "drop a link. get vertical clips." / "cook my clips" / "cooking…" /
  "your clips are ready ✓".
- **Lowercase by default.** Labels, buttons, and status text read lowercase;
  the CSS may uppercase field labels on screen, the source text stays casual.
- **One slang word per line, max two.** `fr`, `no cap`, `lowkey`, `cook`,
  `bestie`, `ate` used sparingly and only where they land. The verb does the
  work ("cook my clips"), the slang is seasoning.
- **Sound like a friend who knows the tool.** Direct address ("hit download
  to save them"), contractions, fragments over sentences.
- **Keep counters and numbers visible.** Clip counts (`prepping your
  clip… 2/3`), speech counters, elapsed time, percentages — voice wraps the
  facts, never replaces them.

## Don't

- **Never slang the actionable core of an instruction.** Install steps,
  paths, URLs, versions, the PIN flow, and recovery steps stay crystal
  clear; slang goes at the edges only ("first launch takes a sec, no cap.
  if it hangs: start the engine yourself (`engine\neon\run.ps1`), then
  open …"). Commands, paths, and links in README quickstart are
  byte-identical — only prose tone changes.
- **Errors keep the real cause readable.** Engine error text passes through
  raw. Fallback error copy names the fix ("engine glitched — see the
  message above, then hit cook my clips again"), never a vague "oops".
- **No new emojis.** The ⚡ on the main button was dropped (the pink button
  is already loud; the bolt was upstream NeonClipping flavor, and dropping
  it marks Clipper's own front door). Existing `✓` / `↓` symbols stay.
  Upstream mobile emojis (🎬 🔥 ✂) stay as-is until that surface is ours.
- **Brand stays "Clipper".** Don't respell, don't add mascots.
- **Arabic stays exact.** The language option label `العربية` is never
  reworded, and any Arabic copy stays semantically identical.

## Engine stage strings → display voice

Engine stage strings live in `engine/neon/app.py` and are **not** edited
for voice — logs, other surfaces, and tests read them raw. `simple.html`
translates at display time via `displayStage()` (substring match, most
specific rule first, clip/speech counters preserved, raw fallback):

| Engine stage (app.py) | Shown on /simple |
|---|---|
| `Starting` | `warming up… hold tight` |
| `Reading video info` | `reading your video…` |
| `Downloading audio … MB` / `Downloading source …` | `downloading the audio…` / `grabbing your video…` |
| `Finding moments in audio · working Ns …` | `hunting for the best moments… Ns in` |
| `Checking action in the best moments` | `checking what is popping on screen…` |
| `Reviewing finalists for complete moments` | `picking the best moments…` |
| `Fetching only the chosen sections` | `grabbing just the good parts…` |
| `Preparing clip i/N` | `prepping your clip… i/N` |
| `Writing opening heading i/N` | `writing the opening hook… i/N` |
| `Checking facecam … i/N locally` | `checking the facecam… i/N` |
| `Accurate captions i/N · speech a/b s` | `adding captions… i/N · speech a/bs` |
| `Fixing caption spelling i/N` | `fixing caption spelling… i/N` |
| `Exporting clip i/N` | `exporting your clip… i/N — almost there` |
| `Rendered i/N` | `clip rendered ✓ i/N` |
| `Skipped clip i: … frozen …` | `skipped a frozen clip — next one up i/N` |
| `Rendering clips` | `rendering your clips…` |
| `Resuming saved moments` | `picking up where we left off…` |
| `Reading the stream chat …` | `peeking at stream chat…` |
| `Clips ready` | `your clips are ready ✓` |
| `No moments matched …` and anything unknown | **raw stage text, unchanged** |

Mobile (`/m`) shows the raw stage plus a Gen Z suffix for now; if it grows
its own `displayStage`, mirror this table.

## Before → after (main strings)

| Surface | Before | After |
|---|---|---|
| simple | `Paste a link. Get vertical clips — with captions if you want them.` | `drop a link. get vertical clips. captions if you want 'em.` |
| simple | `⚡ Make clips` | `cook my clips` |
| simple | `Captions` / `On` / `Off` | `captions — on or off, your call` / `on` / `off` |
| simple | `Clean — best for Arabic` | `clean — best for arabic (no scrambled words)` |
| simple | `Clips to make` | `how many clips?` |
| simple | `Downloading your video` → `Finding the best moments` → `Preparing your clips` → `Rendering your clips` | `grabbing your video` → `hunting the best moments` → `prepping your clips` → `rendering your clips` |
| simple | `Working…` (button + status fallback) | `cooking…` |
| simple | `Paste a video link first.` | `paste a video link first, bestie — the box is right there.` |
| simple | `· updated Xs ago` | `· last ping Xs ago` |
| simple (eta, new) | — | `· estimating…` before any basis exists; then `· ~40s left` / `· about 2 min left` / `· about 1h 2m left` as it smooths in; `· almost done` under 10s. Done keeps `done in 1:23 ✓ …` (eta span clears). |
| simple | `Still working — this step can take a few minutes … a quiet step is not a stuck one.` | `still cooking — this step can take a few minutes on long videos. no need to refresh; quiet does not mean stuck.` |
| simple | `Done in 1:23 ✓ — tap Download MP4 to save.` | `done in 1:23 ✓ your clips are ready — hit download to save them.` |
| simple | `Something went wrong on the engine.` | `engine glitched — see the message above, then hit cook my clips again.` |
| simple | `Score 87 · …` / `↓ Download MP4` / `↓ SRT` | `score 87 · …` / `↓ download mp4` / `↓ srt captions` |
| simple (history tab) | — (new) | tabs `make clips` / `history`; empty state `nothing here yet — cook your first clip, bestie.`; search miss `no clips match that search — try another word.` |
| simple (history actions) | — (new) | `play` / `↓ download mp4` / `↓ srt captions` / `↓ ass captions` / `copy file` / `send / show in folder` / `rename` / `delete`; toasts `copied ✓ paste it into explorer, whatsapp or telegram.` / `folder opened with your clip picked out ✓ right-click it → send to / share.` / `renamed ✓` / `deleted ✓ gone.` |
| simple | `Advanced studio · Phone view · Clipper is free & open-source (AGPL-3.0)` | `advanced studio · phone view · clipper is free + open-source (AGPL-3.0)` |
| desktop loader | `Starting the Clipper engine…` | `warming up the engine… hold tight` |
| desktop loader | `The engine did not start. Start it manually (…), then reopen Clipper.` | `engine didn't start — start it manually (…), then reopen Clipper.` |
| mobile (link card) | `🎬 Make clips from a link` | `🎬 cook clips from a link` |
| mobile (link card) | `⚡ Make clips on the PC` | `cook clips on the pc` |
| mobile (link card) | `Starting on the PC… keep this page open.` | `starting on your pc… keep this page open, it is doing the heavy lifting.` |
| mobile (link card) | `Done ✓ clips are below — tap ↓ Save …` | `done ✓ clips are below — tap ↓ save …` |
| README | `**Paste a link. Get vertical clips.**` | `**drop a link. get vertical clips.**` |
| README | `Press **Make clips**` | `hit **cook my clips**` |

## Deliberately left un-Gen-Z'd (this pass)

- **Advanced studio** (`engine/neon/index.html` + `app.js`) — upstream
  NeonClipping UI, untouched. Inventory for a future pass: nav ("Create
  clips", "My clips", "Creators", "Campaigns", "Report a problem"), header
  ("Long video. Big moments.", "Paste a link. Get captioned 9:16 clips in
  about two minutes…"), steps 01–05 ("Bring your video", "Get preview",
  "Make clips", "Make it your format", "Burn in subtitles", caption style
  names, "Export clip", "Your clips, ready to go."), live clipping, library,
  timeline studio, and publish panels.
- **Mobile upstream rest** (`/m` PIN gate, live-clipping card, chat-hype
  card, clips list) — upstream NeonClipping language, untouched. Only the
  Clipper-owned "make clips from a link" card and its status strings got
  the voice. The PIN instruction in particular stays plain until that card
  is ours to rewrite.
- **Engine strings in `app.py`** — displayed raw elsewhere (mobile, advanced
  studio, logs); translated only inside `simple.html` via `displayStage()`.
  Caller-supplied error text and clip `reason`/`why` text also pass through
  raw — voice never buries a cause.
- **`install.ps1` upstream messages** — still Hinglish upstream wording;
  rewriting the installer is a separate pass (noted in README).
- **Arabic option label `العربية`** — byte-identical, per voice rules above.
