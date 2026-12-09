# -*- coding: utf-8 -*-
"""Focused failure-mode tests for FFmpeg cleanup and publish idempotency."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    from . import caption_renderer, ffmpeg_runner, orchestrator, publish_ledger
except ImportError:
    from tools.social_automation import caption_renderer, ffmpeg_runner, orchestrator, publish_ledger


class FakeSleepingProcess:
    """A process-shaped object that never exits until the runner kills it."""

    pid = 999999
    stdout = io.StringIO("")
    stderr = io.StringIO("fake process held without progress\n")

    def __init__(self, *args, **kwargs):
        self.returncode = None

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9

    def wait(self):
        return self.returncode


class ReliabilityTests(unittest.TestCase):
    def test_stalled_ffmpeg_is_killed_and_partial_removed(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "clip.mp4"
            clock = iter(range(1000))
            kill_commands = []
            def fake_run(command, **kwargs):
                if command[0] == "taskkill":
                    kill_commands.append(command)
                return SimpleNamespace(returncode=0, stdout="0")
            with patch.object(ffmpeg_runner, "_binary", return_value="ffmpeg"), \
                 patch.object(ffmpeg_runner.time, "monotonic", side_effect=lambda: next(clock)), \
                 patch.object(ffmpeg_runner.time, "sleep"), \
                 patch.object(ffmpeg_runner, "_is_windows", return_value=True), \
                 patch.object(ffmpeg_runner.subprocess, "run", side_effect=fake_run):
                with self.assertRaisesRegex(RuntimeError, "stalled"):
                    ffmpeg_runner.run_ffmpeg(["-i", "ignored"], target, 10,
                                             _popen=FakeSleepingProcess)
            self.assertEqual(kill_commands, [["taskkill", "/PID", "999999", "/T", "/F"]])
            self.assertFalse(target.with_name("clip.partial.mp4").exists())
            self.assertFalse(target.exists())

    def test_stale_attempting_becomes_ambiguous_and_blocks_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            clip = root / "clip.mp4"
            clip.write_bytes(b"stable clip contents")
            db = root / "ledger.sqlite"
            publish_ledger.set_state(clip, "tiktok", "attempting", schedule_utc="2026-12-01T11:30:00+00:00", db_path=db)
            publish_ledger.mark_stale_attempts_ambiguous(db_path=db)
            self.assertEqual(publish_ledger.state_for(clip, "tiktok", db_path=db), "ambiguous")
            self.assertTrue(publish_ledger.blocks_retry(publish_ledger.state_for(clip, "tiktok", db_path=db)))
            self.assertIn("2026-12-01 12:30", publish_ledger.reserved_slots(db_path=db))

    @unittest.skipIf(os.environ.get("SOCIAL_SKIP_SLOW") == "1", "slow real-process test skipped")
    def test_real_stalled_encoder_is_killed_and_leaves_no_orphan(self):
        """A real process that never reports progress must die at the 90 s stall limit."""
        holder: dict[str, object] = {}

        class TrackingPopen:
            def __init__(self, command, **kwargs):
                holder["process"] = subprocess.Popen(command, **kwargs)

            def __getattr__(self, name):
                return getattr(holder["process"], name)

        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "clip.mp4"
            started = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, "stalled"):
                ffmpeg_runner.run_supervised(
                    [sys.executable, "-c", "import time; time.sleep(600)"],
                    target, 10, _popen=TrackingPopen, label="FakeEncoder")
            elapsed = time.monotonic() - started
            pid = holder["process"].pid
        self.assertLess(elapsed, 130, "stall detection must fire near 90 s")
        listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                 capture_output=True, text=True)
        self.assertNotIn(str(pid), listing.stdout, "the encoder process tree must not survive")
        self.assertFalse(target.exists())
        self.assertFalse(target.with_name("clip.partial.mp4").exists())

    def test_no_captions_mode_crops_without_subtitles(self):
        """Engine 'none' must produce a clean 1080x1920 vertical encode with no subtitle filter."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "clean.mp4"
            source.write_bytes(b"source")
            output = root / "vertical.mp4"
            captured: dict[str, object] = {}

            def fake_run_ffmpeg(args, out_path, expected_duration, **_kwargs):
                captured["args"] = args
                captured["out_path"] = out_path
                captured["duration"] = expected_duration
                return out_path

            with patch.object(caption_renderer.subprocess, "run",
                              return_value=SimpleNamespace(stdout="25/1\n")), \
                 patch.object(caption_renderer, "run_ffmpeg", side_effect=fake_run_ffmpeg):
                result = caption_renderer.render_captioned_clip(
                    source, None, 10_000, 40_000, output, trim_from_source=True, engine="none",
                )

            self.assertEqual(result, output)
            args = captured["args"]
            vf = args[args.index("-vf") + 1]
            self.assertEqual(vf, "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920")
            self.assertNotIn("subtitles=", vf)
            self.assertEqual(args[args.index("-r") + 1], "24")
            self.assertFalse(output.with_suffix(".ass").exists())

    def test_no_captions_run_bypasses_review_gate_while_legacy_run_stays_blocked(self):
        """Uncaptioned runs proceed without REVIEW_REQUIRED.md; legacy captioned runs stay blocked."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "clips" / "tiktok").mkdir(parents=True)
            (root / "clips" / "tiktok" / "01_sample.mp4").write_bytes(b"mp4")
            (root / "posts" / "tiktok").mkdir(parents=True)
            (root / "posts" / "tiktok" / "01_sample.txt").write_text("Clean post copy #islam", encoding="utf-8")
            (root / "00_AUTOCLIP_RUN.json").write_text(
                json.dumps({"caption_engine": "none", "selection_method": "transcript_llm"}),
                encoding="utf-8",
            )

            # 1. Clean no-captions run has no REVIEW_REQUIRED.md and completes dry-run planning.
            with patch.object(orchestrator, "mark_stale_attempts_ambiguous"), \
                 patch.object(orchestrator, "ledger_reserved_slots", return_value=set()):
                report = orchestrator.process_existing_clips(root, dry_run=True, caption_engine="none")
            self.assertIsNone(report)

            # 2. If REVIEW_REQUIRED.md is present (legacy burned-in run), default 'none' still blocks it.
            (root / "REVIEW_REQUIRED.md").write_text("# Review required\n", encoding="utf-8")
            with patch.object(orchestrator, "mark_stale_attempts_ambiguous"), \
                 patch("builtins.print") as mock_print:
                blocked = orchestrator.process_existing_clips(root, dry_run=True, caption_engine="none")
            self.assertIsNone(blocked)
            printed = " ".join(" ".join(str(a) for a in call.args) for call in mock_print.call_args_list)
            self.assertIn("[BLOCKED] Caption review is required", printed)


if __name__ == "__main__":
    unittest.main()
