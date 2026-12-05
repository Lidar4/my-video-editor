"""Media inspection helpers backed by FFprobe.

This module sends only a JSON metadata query to FFprobe. It does not open or
load media payloads into Python memory.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from engine.ffmpeg import FFmpegError, FFmpegManager


class MediaProbeError(RuntimeError):
    """Structured media-inspection error."""

    def __init__(self, code: str, message: str, *, details: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, str | None]:
        """Return a JSON-serializable representation of this error."""
        return {"code": self.code, "message": self.message, "details": self.details}


def _safe_float(value: Any) -> float | None:
    """Convert a FFprobe numeric string to float, returning None if invalid."""
    if value is None:
        return None
    try:
        number = float(value)
        return number if number >= 0 else None
    except (TypeError, ValueError):
        return None


def _frame_rate(stream: dict[str, Any]) -> float | None:
    """Resolve average frame rate, falling back to the base frame rate."""
    for key in ("avg_frame_rate", "r_frame_rate"):
        value = stream.get(key)
        if not isinstance(value, str) or "/" not in value:
            if isinstance(value, (int, float)):
                number = float(value)
                if number > 0:
                    return number
            continue
        numerator_text, denominator_text = value.split("/", 1)
        try:
            numerator = float(numerator_text)
            denominator = float(denominator_text)
            if denominator > 0:
                result = numerator / denominator
                if result > 0:
                    return result
        except (TypeError, ValueError, ZeroDivisionError):
            continue
    return None


def probe_media(
    input_path: str | os.PathLike[str],
    manager: FFmpegManager,
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Inspect a media file using FFprobe and return a structured dictionary.

    Args:
        input_path: Path to the input media file.
        manager: Existing FFmpegManager that owns discovered FFmpeg executables.
        timeout: Optional FFprobe command timeout in seconds.

    Returns:
        A dictionary containing duration, dimensions, frame_rate, codecs, audio,
        file_size, pixel_format and a basic stream presence indicator.

    Raises:
        MediaProbeError: For missing input, invalid JSON, FFprobe failure, or a
            file that contains no usable video stream.
    """
    path = Path(input_path).expanduser()
    if not path.exists():
        raise MediaProbeError("INVALID_INPUT", f"Input video does not exist: {path}")
    if not path.is_file():
        raise MediaProbeError("INVALID_INPUT", f"Input path is not a regular file: {path}")

    try:
        file_size = path.stat().st_size
    except OSError as exc:
        raise MediaProbeError("INVALID_INPUT", f"Could not inspect input file: {path}", details=str(exc)) from exc

    arguments = [
        "-v",
        "error",
        "-show_entries",
        "format=duration,size:stream=index,codec_type,codec_name,width,height,pix_fmt,avg_frame_rate,r_frame_rate,duration",
        "-of",
        "json",
        str(path),
    ]

    try:
        result = manager.run_ffprobe(arguments, timeout=timeout)
    except FFmpegError as exc:
        code = "INVALID_VIDEO" if exc.code == "COMMAND_FAILED" else exc.code
        message = "FFprobe could not read the input video." if exc.code == "COMMAND_FAILED" else exc.message
        raise MediaProbeError(code, message, details=exc.details) from exc

    try:
        metadata = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MediaProbeError(
            "INVALID_VIDEO",
            "FFprobe returned invalid JSON metadata.",
            details=str(exc),
        ) from exc

    if not isinstance(metadata, dict):
        raise MediaProbeError("INVALID_VIDEO", "FFprobe returned an unexpected metadata structure.")

    streams = metadata.get("streams")
    if not isinstance(streams, list):
        streams = []

    video_stream = next(
        (stream for stream in streams if isinstance(stream, dict) and stream.get("codec_type") == "video"),
        None,
    )
    audio_stream = next(
        (stream for stream in streams if isinstance(stream, dict) and stream.get("codec_type") == "audio"),
        None,
    )

    if video_stream is None:
        raise MediaProbeError("INVALID_VIDEO", f"Input contains no usable video stream: {path}")

    format_metadata = metadata.get("format")
    format_metadata = format_metadata if isinstance(format_metadata, dict) else {}

    duration = _safe_float(format_metadata.get("duration"))
    if duration is None:
        duration = _safe_float(video_stream.get("duration"))

    width = video_stream.get("width")
    height = video_stream.get("height")
    width = int(width) if isinstance(width, int) and width > 0 else None
    height = int(height) if isinstance(height, int) and height > 0 else None

    reported_size = _safe_float(format_metadata.get("size"))
    actual_size = int(reported_size) if reported_size is not None and reported_size >= 0 else file_size

    return {
        "path": str(path),
        "duration": duration,
        "width": width,
        "height": height,
        "frame_rate": _frame_rate(video_stream),
        "video_codec": video_stream.get("codec_name"),
        "audio_codec": audio_stream.get("codec_name") if audio_stream is not None else None,
        "has_audio": audio_stream is not None,
        "file_size": actual_size,
        "pixel_format": video_stream.get("pix_fmt"),
        "has_video": True,
    }
