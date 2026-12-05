"""FFmpeg-backed image resizing, color correction, and sharpening."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any, Callable

from engine.ffmpeg import FFmpegManager
from engine.media_common import MediaOperationError, finite_number, require_module_enabled, run_operation, validate_paths

_SUPPORTED_OUTPUTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def process_image(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    manager: FFmpegManager,
    *,
    max_dimension: int | None = None,
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    sharpen: float = 0.0,
    quality: int = 92,
    timeout: float | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Callable[[dict[str, str]], None] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Resize with Lanczos, adjust color, and optionally sharpen one image.

    This is conventional image processing, not AI upscaling. Enlarging an image
    is possible with a dimension above the input size but creates no new detail.
    """
    require_module_enabled("image")
    source, destination = validate_paths(input_path, output_path)
    if destination.suffix.lower() not in _SUPPORTED_OUTPUTS:
        raise MediaOperationError("INVALID_PARAMETERS", f"Unsupported output image extension: {destination.suffix}")
    if max_dimension is not None and (
        isinstance(max_dimension, bool) or not isinstance(max_dimension, int) or not 2 <= max_dimension <= 16384
    ):
        raise MediaOperationError("INVALID_PARAMETERS", "max_dimension must be an integer from 2 to 16384.")
    brightness = finite_number(brightness, "brightness", -1.0, 1.0)
    contrast = finite_number(contrast, "contrast", 0.0, 3.0)
    saturation = finite_number(saturation, "saturation", 0.0, 3.0)
    sharpen = finite_number(sharpen, "sharpen", 0.0, 2.0)
    if isinstance(quality, bool) or not isinstance(quality, int) or not 1 <= quality <= 100:
        raise MediaOperationError("INVALID_PARAMETERS", "quality must be an integer from 1 to 100.")

    filters: list[str] = []
    if (brightness, contrast, saturation) != (0.0, 1.0, 1.0):
        filters.append(f"eq=brightness={brightness:.6g}:contrast={contrast:.6g}:saturation={saturation:.6g}")
    if max_dimension is not None:
        filters.append(f"scale=w={max_dimension}:h={max_dimension}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos")
    if sharpen > 0:
        filters.append(f"unsharp=5:5:{sharpen:.6g}:5:5:0")

    args: list[str | os.PathLike[str]] = ["-i", source, "-map", "0:v:0", "-frames:v", "1"]
    if filters:
        args.extend(["-vf", ",".join(filters)])
    if destination.suffix.lower() in {".jpg", ".jpeg"}:
        args.extend(["-q:v", str(max(2, min(31, round(31 - quality * 0.29))))])
    elif destination.suffix.lower() == ".webp":
        args.extend(["-quality", str(quality)])
    args.append(destination)
    result = run_operation(manager, source, destination, args, timeout=timeout, cancel_event=cancel_event,
                           progress_callback=progress_callback, overwrite=overwrite)
    result["filters"] = filters
    result["processing"] = "lanczos-resize-and-classic-filters"
    return result
