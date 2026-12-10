// Unit tests for the /simple ETA estimator (eta* functions in simple.html).
// Run: node engine/neon/tests/test_eta.js   (extracts the ETA-BEGIN..END block)
const fs = require('fs');
const path = require('path');
const html = fs.readFileSync(path.join(__dirname, '..', 'simple.html'), 'utf8');
const m = html.match(/\/\* ETA-BEGIN \*\/([\s\S]*?)\/\* ETA-END \*\//);
if (!m) { console.error('ETA block not found'); process.exit(1); }
eval(m[1]); // defines etaParseClip, etaParseSpeech, createEtaState, etaUpdate, etaEstimateSec, etaFormat, etaRawSec

let fail = 0;
function ok(cond, label) { console.log((cond ? 'OK   ' : 'FAIL ') + label); if (!cond) fail++; }
function approx(got, want, tol, label) {
  ok(got != null && isFinite(got) && Math.abs(got - want) <= want * tol,
    label + ' (got=' + (got == null ? 'null' : Math.round(got)) + ' want~' + want + ' ±' + Math.round(want * tol) + 's)');
}
// drive a poll sequence: each poll [tSec, stage, clipsDone, candidates, progress]
function drive(polls) {
  const st = createEtaState();
  return polls.map(p => {
    const now = p[0] * 1000;
    etaUpdate(st, { stage: p[1], clipsDone: p[2] || 0, candidates: p[3] || 0, progress: p[4], clipAudioSec: p[5] || 0, clipStartedAgoSec: p[6] }, now);
    return { t: p[0], eta: etaEstimateSec(st, now), fmt: etaFormat(etaEstimateSec(st, now)) };
  });
}
function finiteClamped(seq, label) {
  ok(seq.every(r => r.eta == null || (isFinite(r.eta) && r.eta >= 0)), label + ': estimates finite and >= 0');
}

// --- parsers: clip counter must not swallow the speech counter ---
const c1 = etaParseClip('Accurate captions 1/1 · speech 25/45 s');
ok(c1 && c1.i === 1 && c1.n === 1, 'etaParseClip reads i/N before speech counter');
const s1 = etaParseSpeech('Accurate captions 1/1 · speech 25/45 s');
ok(s1 && s1.a === 25 && s1.b === 45, 'etaParseSpeech reads a/b s');
ok(etaParseClip('Finding moments in audio') === null, 'etaParseClip null on analyze stage');

// --- scenario 1: cold start / progress stuck at 0.6 -> estimating…, never a guess ---
const cold = drive([
  [0, 'Starting', 0, 0, 0],
  [10, 'Downloading audio 40/120 MB', 0, 0, 0.05],
  [20, 'Finding moments in audio', 0, 0, 0.3],
  [30, 'Finding moments in audio · working 30s', 0, 3, 0.52],
  [40, 'Rendering clips', 0, 3, 0.6],
]);
ok(cold.every(r => r.eta === null), 'no basis (incl. progress stuck at 0.6) -> null ETA');
ok(cold.every(r => r.fmt === 'estimating…'), 'no basis -> "estimating…"');

// --- scenario 2: speech counter, single clip (the exact-time proof shape) ---
// Truth: prep seen t10, speech 3/30 at t30 then +3 audio-s per 10 wall-s
// (rate 0.3), transcription of 30s ends t120, export tail 22s -> done ~t142.
const p2 = [[0, 'Starting', 0], [10, 'Preparing clip 1/1', 0], [20, 'Accurate captions 1/1', 0]];
for (let a = 3; a <= 30; a += 3) p2.push([20 + a * 10 / 3, 'Accurate captions 1/1 · speech ' + a + '/30 s', 0]);
p2.push([130, 'Exporting clip 1/1', 0]);
const q2 = drive(p2.map(p => [p[0], p[1], p[2], 0, 0.6, p[0] >= 10 ? 30 : 0])); // progress pinned at 0.6; planned clip = 30 audio-s
finiteClamped(q2, 'speech scenario');
const at = (seq, t) => seq.filter(r => r.t === t)[0];
approx(at(q2, 40).eta, 102, 0.25, 'speech rate ETA early (t40, true remaining ~102)');
approx(at(q2, 100).eta, 42, 0.35, 'speech rate ETA late (t100, true remaining ~42)');
const seen = q2.filter(r => r.eta != null);
let maxRise = 0;
for (let i = 1; i < seen.length; i++) maxRise = Math.max(maxRise, seen[i].eta - seen[i - 1].eta);
ok(maxRise <= 5, 'speech ETA never jumps up between polls (max rise ' + Math.round(maxRise) + 's)');

// --- scenario 3: per-clip calibration across a 3-clip job ---
// Truth: each clip ~100s prep-start->done (15s overhead, 70s speech at rate
// 0.4 over 28 audio-s, 15s export); job done ~t300.
const q3 = drive([
  [0, 'Preparing clip 1/3', 0, 0, 0.6],
  [20, 'Accurate captions 1/3 · speech 2/28 s', 0],
  [40, 'Accurate captions 1/3 · speech 10/28 s', 0],
  [60, 'Accurate captions 1/3 · speech 18/28 s', 0],
  [85, 'Exporting clip 1/3', 0],
  [100, 'Rendered 1/3', 1],
  [115, 'Preparing clip 2/3', 1],
  [135, 'Accurate captions 2/3 · speech 2/28 s', 1],
  [160, 'Accurate captions 2/3 · speech 12/28 s', 1],
  [185, 'Exporting clip 2/3', 1],
  [200, 'Rendered 2/3', 2],
  [215, 'Preparing clip 3/3', 2],
  [235, 'Accurate captions 3/3 · speech 2/28 s', 2],
  [260, 'Accurate captions 3/3 · speech 12/28 s', 2],
  [285, 'Exporting clip 3/3', 2],
].map(p => [p[0], p[1], p[2], 0, 0.6, 28])); // planned clip = 28 audio-s each
finiteClamped(q3, 'calibration scenario');
approx(at(q3, 60).eta, 240, 0.25, 'ETA during clip 1 speech (true remaining ~240)');
approx(at(q3, 160).eta, 140, 0.25, 'ETA during clip 2 speech, calibrated (true remaining ~140)');
approx(at(q3, 260).eta, 40, 0.5, 'ETA during clip 3 speech, calibrated (true remaining ~40)');
const seen3 = q3.filter(r => r.eta != null);
let maxRise3 = 0;
for (let i = 1; i < seen3.length; i++) maxRise3 = Math.max(maxRise3, seen3[i].eta - seen3[i - 1].eta);
ok(maxRise3 <= 12, 'calibrated ETA is monotonic-ish (max rise ' + Math.round(maxRise3) + 's)');

// --- scenario 3b: prior only — no speech sample ever arrives (live shape) ---
// Truth (measured on this machine): 25 audio-s clip, Preparing t0,
// "Transcribing selected clip locally" t28-101 with zero speech reports,
// Exporting t103, done t121. Prior: 18+10 first-clip + 25*3.9 = 125.5s total.
const q3b = drive([
  [0, 'Preparing clip 1/1', 0, 0, 0.6, 25, 0],
  [15, 'Accurate captions 1/1 · Loading local speech model (first use may download it)', 0, 0, 0.6, 25],
  [30, 'Accurate captions 1/1 · Transcribing selected clip locally', 0, 0, 0.6, 25],
  [60, 'Accurate captions 1/1 · Transcribing selected clip locally', 0, 0, 0.6, 25],
  [90, 'Accurate captions 1/1 · Transcribing selected clip locally', 0, 0, 0.6, 25],
  [105, 'Exporting clip 1/1', 0, 0, 0.6, 25],
]);
finiteClamped(q3b, 'prior-only scenario');
ok(at(q3b, 30).eta != null, 'prior gives an ETA during silent transcription (t30)');
approx(at(q3b, 30).eta, 91, 0.25, 'prior ETA at t30 (true remaining ~91)');
approx(at(q3b, 60).eta, 61, 0.35, 'prior ETA at t60 (true remaining ~61)');

// --- scenario 4: smoothing damps a sudden rate drop ---
{
  const st = createEtaState();
  const upd = (t, stage) => etaUpdate(st, { stage: stage, clipsDone: 0, candidates: 0 }, t * 1000);
  upd(0, 'Preparing clip 1/1'); upd(10, 'Accurate captions 1/1 · speech 4/40 s');
  upd(20, 'Accurate captions 1/1 · speech 8/40 s'); upd(30, 'Accurate captions 1/1 · speech 12/40 s');
  const before = etaEstimateSec(st, 30000);
  const rawBefore = etaRawSec(st, 30000);
  const clone = JSON.parse(JSON.stringify(st));
  etaUpdate(clone, { stage: 'Accurate captions 1/1 · speech 13/40 s', clipsDone: 0, candidates: 0 }, 40000);
  const rawAfter = etaRawSec(clone, 40000);
  upd(40, 'Accurate captions 1/1 · speech 13/40 s');
  const after = etaEstimateSec(st, 40000);
  const rawJump = rawAfter - rawBefore, smoothJump = after - before;
  ok(rawJump > 15 && smoothJump < rawJump * 0.8,
    'EMA damps rate-drop jump (raw +' + Math.round(rawJump) + 's, smoothed +' + Math.round(smoothJump) + 's)');
}

// --- scenario 5: edge cases ---
const glitch = drive([
  [0, 'Preparing clip 1/1', 0],
  [10, 'Accurate captions 1/1 · speech 20/10 s', 0], // a > b glitch
  [20, 'Accurate captions 1/1 · speech 25/10 s', 0],
]);
finiteClamped(glitch, 'a>b glitch');
ok(etaFormat(glitch[2].eta) === 'almost done', 'a>b clamps to ~0 -> "almost done" (got ' + glitch[2].eta + ')');
const noCount = drive([
  [0, 'Accurate captions · speech 5/45 s', 0],
  [10, 'Accurate captions · speech 8/45 s', 0],
]);
ok(noCount[1].eta != null && isFinite(noCount[1].eta) && noCount[1].eta > 0,
  'speech without i/N still estimates from this clip alone (got ' + (noCount[1].eta && Math.round(noCount[1].eta)) + ')');
const frozen = drive([
  [0, 'Preparing clip 1/2', 0],
  [10, 'Accurate captions 1/2 · speech 5/45 s', 0],
  [20, 'Accurate captions 1/2 · speech 5/45 s', 0], // counter frozen: no new rate sample
  [30, 'Accurate captions 1/2 · speech 5/45 s', 0],
]);
ok(frozen.every(r => r.eta == null || isFinite(r.eta)), 'frozen speech counter never yields Infinity/NaN');
ok(etaFormat(null) === 'estimating…' && etaFormat(5) === 'almost done' && etaFormat(40) === '~40s left'
  && etaFormat(125) === 'about 2 min left' && etaFormat(3700) === 'about 1h 2m left' && etaFormat(Infinity) === 'estimating…',
  'etaFormat strings (estimating… / almost done / ~40s left / about 2 min left / about 1h 2m left)');

// exported for the live-proof harness (analysis/clipper_eta/eta_live.js on stdin)
if (typeof module !== 'undefined' && module.exports) module.exports = { etaParseClip, etaParseSpeech, createEtaState, etaUpdate, etaEstimateSec, etaFormat, etaRawSec };

console.log(fail === 0 ? 'ALL OK' : fail + ' FAILURES');
process.exit(fail ? 1 : 0);
