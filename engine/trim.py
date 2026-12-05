"""Video trimming action using FFmpeg streaming processing."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any, Callable, Mapping

from engine.ffmpeg import FFmpegError, FFmpegManager
from engine.probe import MediaProbeError, probe_media


class TrimError(RuntimeError):
    """Structured trimming error."""

    def __init__(self, code: str, message: str, *, details: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, str | None]:
        return {"code": self.code, "message": self.message, "details": self.details}


def _positive_number(value: Any, name: str) -> float:
    """Validate a positive finite numeric parameter."""
    if isinstance(value, bool):
        raise TrimError("INVALID_PARAMETERS", f"{name} must be a positive number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise TrimError("INVALID_PARAMETERS", f"{name} must be a positive number") from exc
    if number <= 0:
        raise TrimError("INVALID_PARAMETERS", f"{name} must be greater than zero")
    if number != number or number in (float("inf"), float("-inf")):
        raise TrimError("INVALID_PARAMETERS", f"{name} must be a finite number")
    return number


def trim_video(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    manager: FFmpegManager,
    *,
    start: float | None = None,
    end: float | None = None,
    duration: float | None = None,
    timeout: float | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Callable[[dict[str, str]], None] | None = None,
) -> dict[str, Any]:
    """Trim an input video without loading the video into Python memory.

    Exactly one of ``end`` or ``duration`` may be supplied. ``start`` defaults
    to zero. FFmpeg streams and copy/transcode policy are kept conservative for
    Android: streams are copied where possible, so no extra intermediate files
    are created.

    Returns:
        A structured dictionary containing output, duration, file_size and status.

    Raises:
        TrimError: For missing inputs, invalid parameters, out-of-range ranges,
            FFmpeg failures, cancellation, or missing output.
    """
    source = Path(input_path).expanduser()
    destination = Path(output_path).expanduser()

    if not source.exists():
        raise TrimError("INVALID_INPUT", f"Input video does not exist: {source}")
    if not source.is_file():
        raise TrimError("INVALID_INPUT", f"Input path is not a regular file: {source}")

    try:
        if source.resolve() == destination.resolve():
            raise TrimError("INVALID_OUTPUT", "Output path must differ from the input path")
    except OSError:
        pass

    if end is not None and duration is not None:
        raise TrimError("INVALID_PARAMETERS", "Use end or duration, not both")

    start_value = 0.0 if start is None else _positive_number(start, "start")
    if start is None:
        start_value = 0.0

    if end is not None:
        end_value = _positive_number(end, "end")
        if end_value <= start_value:
            raise TrimError("INVALID_PARAMETERS", "end must be greater than start")
        duration_value = end_value - start_value
    elif duration is not None:
        duration_value = _positive_number(duration, "duration")
        end_value = start_value + duration_value
    else:
        raise TrimError("INVALID_PARAMETERS", "Either end or duration is required")

    if duration_value <= 0:
        raise TrimError("INVALID_PARAMETERS", "Trim duration must be positive")

    try:
        media = probe_media(source, manager, timeout=timeout)
    except MediaProbeError as exc:
        raise TrimError(exc.code, exc.message, details=exc.details) from exc

    media_duration = media.get("duration")
    if isinstance(media_duration, (int, float)) and media_duration > 0:
        if start_value >= float(media_duration):
            raise TrimError(
                "OUT_OF_RANGE",
                f"Start time {start_value:g} exceeds input duration {float(media_duration):g}",
            )
        if end_value > float(media_duration) + 1e-6:
            raise TrimError(
                "OUT_OF_RANGE",
                f"Trim range ends at {end_value:g}, beyond input duration {float(media_duration):g}",
            )

    destination.parent.mkdir(parents=True, exist_ok=True)

    # Stream-copy preserves all available streams and avoids full-frame decoding.
    # AAC/audio stream copy remains valid for common MP4 inputs. -sn avoids creating
    # subtitle intermediates; the requirement asks to preserve audio and video.
    arguments = [
        "-y",
        "-v",
        "error",
        "-i",
        str(source),
        "-ss",
        f"{start_value:.9g}",
        "-t",
        f"{duration_value:.9g}",
        "-map",
        "0:v?",
        "-map",
        "0:a?",
        "-map_metadata",
        "0",
        "-c",
        "copy",
        "-avoid_negative_ts",
        "make_zero",
        str(destination),
    ]

    try:
        manager.run_ffmpeg(
            arguments,
            timeout=timeout,
            cancel_event=cancel_event,
            progress_callback=progress_callback,
            progress=progress_callback is not None,
        )
    except FFmpegError as exc:
        code = exc.code
        if code == "COMMAND_FAILED":
            code = "FFMPEG_FAILED"
        raise TrimError(code, exc.message, details=exc.details) from exc

    try:
        if not destination.is_file() or destination.stat().st_size <= 0:
            raise TrimError("OUTPUT_NOT_CREATED", "FFmpeg completed but the output file was not created or is empty")
        file_size = destination.stat().st_size
    except OSError as exc:
        raise TrimError("OUTPUT_NOT_CREATED", "Could not verify the trimmed output file", details=str(exc)) from exc

    return {
        "output": str(destination),
        "duration": duration_value,
        "file_size": file_size,
        "status": "completed",
    }
