"""Local media inspection helpers beyond the existing FFprobe metadata probe."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from engine.ffmpeg import FFmpegError, FFmpegManager
from engine.media_common import MediaOperationError, require_module_enabled
from engine.probe import MediaProbeError, probe_media


_NUMBER = re.compile(r"([-+]?(?:\d+(?:\.\d*)?|\.\d+))\s*dB")


def analyze_video(input_path: str | os.PathLike[str], manager: FFmpegManager, *, timeout: float | None = None) -> dict[str, Any]:
    """Return FFprobe metadata and FFmpeg volumedetect statistics if audio exists."""
    require_module_enabled("video")
    try:
        metadata = probe_media(input_path, manager, timeout=timeout)
    except MediaProbeError as exc:
        raise MediaOperationError(exc.code, exc.message, details=exc.details) from exc
    result: dict[str, Any] = {"media": metadata, "audio_levels": None}
    if not metadata.get("has_audio"):
        return result
    try:
        command = manager.run_ffmpeg(["-v", "info", "-i", Path(input_path).expanduser(), "-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-"], timeout=timeout)
    except FFmpegError as exc:
        code = "FFMPEG_FAILED" if exc.code == "COMMAND_FAILED" else exc.code
        raise MediaOperationError(code, exc.message, details=exc.details) from exc
    diagnostics = command.stderr
    mean = re.search(r"mean_volume:\s*" + _NUMBER.pattern, diagnostics)
    peak = re.search(r"max_volume:\s*" + _NUMBER.pattern, diagnostics)
    result["audio_levels"] = {
        "mean_db": float(mean.group(1)) if mean else None,
        "peak_db": float(peak.group(1)) if peak else None,
    }
    return result
