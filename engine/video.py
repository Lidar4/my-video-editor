"""FFmpeg-backed video transformations and format conversion."""

from __future__ import annotations

import os
import threading
from typing import Any, Callable

from engine.ffmpeg import FFmpegManager
from engine.media_common import MediaOperationError, finite_number, require_module_enabled, run_operation, validate_paths

_VIDEO_CODECS = {"h264": "libx264", "h265": "libx265", "vp9": "libvpx-vp9", "mpeg4": "mpeg4"}
_AUDIO_CODECS = {"aac": "aac", "opus": "libopus", "mp3": "libmp3lame", "flac": "flac", "copy": "copy"}


def process_video(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    manager: FFmpegManager,
    *,
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    gamma: float = 1.0,
    max_width: int | None = None,
    max_height: int | None = None,
    video_codec: str = "h264",
    audio_codec: str = "aac",
    timeout: float | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Callable[[dict[str, str]], None] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Apply bounded color/resize adjustments and transcode using FFmpeg.

    FFmpeg processes frames as a stream; Python never loads the media payload.
    Codec availability depends on the user's FFmpeg build.
    """
    require_module_enabled("video")
    source, destination = validate_paths(input_path, output_path)
    brightness = finite_number(brightness, "brightness", -1.0, 1.0)
    contrast = finite_number(contrast, "contrast", 0.0, 3.0)
    saturation = finite_number(saturation, "saturation", 0.0, 3.0)
    gamma = finite_number(gamma, "gamma", 0.1, 10.0)
    if video_codec not in _VIDEO_CODECS or audio_codec not in _AUDIO_CODECS:
        raise MediaOperationError("INVALID_PARAMETERS", "Unsupported video or audio codec selection.")

    filters: list[str] = []
    if (brightness, contrast, saturation, gamma) != (0.0, 1.0, 1.0, 1.0):
        filters.append(f"eq=brightness={brightness:.6g}:contrast={contrast:.6g}:saturation={saturation:.6g}:gamma={gamma:.6g}")
    if max_width is not None or max_height is not None:
        width = -2 if max_width is None else _dimension(max_width, "max_width")
        height = -2 if max_height is None else _dimension(max_height, "max_height")
        filters.append(f"scale=w={width}:h={height}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos")

    args: list[str | os.PathLike[str]] = ["-i", source, "-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0"]
    if filters:
        args.extend(["-vf", ",".join(filters)])
    args.extend(["-c:v", _VIDEO_CODECS[video_codec], "-pix_fmt", "yuv420p", "-c:a", _AUDIO_CODECS[audio_codec], destination])
    result = run_operation(manager, source, destination, args, timeout=timeout, cancel_event=cancel_event,
                           progress_callback=progress_callback, overwrite=overwrite)
    result["video_codec"] = video_codec
    result["audio_codec"] = audio_codec
    result["filters"] = filters
    return result


def _dimension(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 2 or value > 16384:
        raise MediaOperationError("INVALID_PARAMETERS", f"{name} must be an integer from 2 to 16384.")
    return value
