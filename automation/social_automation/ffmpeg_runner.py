# -*- coding: utf-8 -*-
"""Run FFmpeg encodes with progress monitoring and atomic output promotion."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable


def _binary(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"Required executable not found on PATH: {name}")
    return found


def _probe(path: Path) -> tuple[float, set[str]]:
    import json

    result = subprocess.run(
        [_binary("ffprobe"), "-v", "error", "-show_entries", "stream=codec_type",
         "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    data = json.loads(result.stdout)
    kinds = {stream.get("codec_type") for stream in data.get("streams", [])}
    return float(data["format"]["duration"]), kinds


def _kill_tree(process) -> None:
    if _is_windows():
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, check=False)
    try:
        process.kill()
    except (OSError, ProcessLookupError):
        pass


def _is_windows() -> bool:
    return os.name == "nt"


def run_supervised(
    command: list[str], out_path: Path, expected_duration: float,
    *, require_av: bool = True, _popen: Callable = subprocess.Popen,
    label: str = "encoder",
    cwd: Path | None = None,
    timeout_s: float | None = None,
) -> Path:
    """Run an encoder with drained pipes, progress monitoring and atomic promotion.

    ``timeout_s`` defaults to ``max(180, 8 * expected_duration)``, which is
    generous for FFmpeg. Remotion renders far slower than realtime on CPU, so it
    passes its own budget instead of being killed mid-render.
    """
    out_path = Path(out_path)
    partial = out_path.with_name(f"{out_path.stem}.partial{out_path.suffix}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        active = subprocess.run(["powershell", "-NoProfile", "-Command",
                                 "@(Get-Process ffmpeg -ErrorAction SilentlyContinue).Count"],
                                capture_output=True, text=True)
        if active.returncode != 0 or active.stdout.strip() != "0":
            raise RuntimeError("Another FFmpeg process is active; refusing to start a concurrent encode.")
    if partial.exists():
        if time.time() - partial.stat().st_mtime < 120:
            raise RuntimeError(f"A fresh partial output exists; refusing a concurrent/duplicate encode: {partial}")
        partial.unlink()
    command = [*command, str(partial)]
    stderr_tail: deque[str] = deque(maxlen=20)
    last_advance = time.monotonic()
    latest_time = -1.0
    hard_timeout = timeout_s if timeout_s is not None else max(180, 8 * expected_duration)

    try:
        process = _popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace", bufsize=1, cwd=cwd)

        def read_progress() -> None:
            nonlocal last_advance, latest_time
            for line in process.stdout:
                key, _, value = line.partition("=")
                if key == "out_time_ms":
                    try:
                        advanced = int(value) / 1_000_000
                        if advanced > latest_time:
                            latest_time = advanced
                            last_advance = time.monotonic()
                    except ValueError:
                        pass
                elif key == "out_time":
                    try:
                        h, m, s = value.strip().split(":")
                        advanced = int(h) * 3600 + int(m) * 60 + float(s)
                        if advanced > latest_time:
                            latest_time = advanced
                            last_advance = time.monotonic()
                    except ValueError:
                        pass
                elif label != "FFmpeg" and line.strip():
                    last_advance = time.monotonic()

        def read_errors() -> None:
            stderr_tail.extend(line.rstrip() for line in process.stderr)

        readers = [threading.Thread(target=read_progress, daemon=True),
                   threading.Thread(target=read_errors, daemon=True)]
        for reader in readers:
            reader.start()
        started = last_advance = time.monotonic()
        failure = None
        while process.poll() is None:
            now = time.monotonic()
            if now - last_advance >= 90:
                failure = f"{label} stalled: no progress advance for 90 seconds"
                break
            if now - started >= hard_timeout:
                failure = f"{label} exceeded its hard timeout"
                break
            time.sleep(0.25)
        if failure:
            _kill_tree(process)
        return_code = process.wait()
        for reader in readers:
            reader.join(timeout=2)
        if failure:
            raise RuntimeError(failure)
        if return_code:
            raise RuntimeError(f"{label} exited with code {return_code}")
        if not partial.is_file():
            raise RuntimeError("FFmpeg exited successfully but produced no partial output")
        duration, kinds = _probe(partial)
        required = {"video", "audio"} if require_av else {"audio"}
        if not required.issubset(kinds):
            raise RuntimeError(f"Encoded file is missing required streams: {sorted(required - kinds)}")
        if abs(duration - expected_duration) > 0.6:
            raise RuntimeError(f"Encoded duration {duration:.3f}s differs from expected {expected_duration:.3f}s")
        os.replace(partial, out_path)
        return out_path
    except Exception as error:
        if partial.exists():
            partial.unlink()
        tail = "\n".join(stderr_tail)
        raise RuntimeError(f"{error}\nLast {label} stderr lines:\n{tail}") from error


def run_ffmpeg(
    args: list[str], out_path: Path, expected_duration: float,
    *, require_av: bool = True, _popen: Callable = subprocess.Popen,
) -> Path:
    """Run FFmpeg with progress monitoring and atomic output promotion."""
    command = [_binary("ffmpeg"), "-nostdin", "-y", "-hide_banner", *args,
               "-progress", "pipe:1", "-nostats"]
    return run_supervised(command, out_path, expected_duration, require_av=require_av,
                          _popen=_popen, label="FFmpeg")
