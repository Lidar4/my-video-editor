"""Optional backend detection. Detection never downloads or initializes models."""

from __future__ import annotations

import importlib.util
import os
import shutil
from typing import Any


def _enabled(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def detect_engines() -> dict[str, dict[str, Any]]:
    """Report enabled state and local availability for optional adapters.

    Core processing uses the installed FFmpeg/FFprobe commands. Other engines
    are informational optional integrations and are not imported automatically.
    """
    ffmpeg_path = os.environ.get("VIDEO_ENGINE_FFMPEG") or shutil.which("ffmpeg")
    ffprobe_path = os.environ.get("VIDEO_ENGINE_FFPROBE") or shutil.which("ffprobe")
    return {
        "ffmpeg": {"enabled": True, "available": bool(ffmpeg_path and ffprobe_path), "path": ffmpeg_path, "required": True},
        "video": {"enabled": _enabled("VIDEO_ENGINE_ENABLE_VIDEO", True), "available": bool(ffmpeg_path and ffprobe_path), "backend": "ffmpeg"},
        "image": {"enabled": _enabled("VIDEO_ENGINE_ENABLE_IMAGE", True), "available": bool(ffmpeg_path and ffprobe_path), "backend": "ffmpeg"},
        "audio": {"enabled": _enabled("VIDEO_ENGINE_ENABLE_AUDIO", True), "available": bool(ffmpeg_path and ffprobe_path), "backend": "ffmpeg"},
        "gstreamer": {"enabled": _enabled("VIDEO_ENGINE_ENABLE_GSTREAMER", False), "available": shutil.which("gst-launch-1.0") is not None},
        "opencv": {"enabled": _enabled("VIDEO_ENGINE_ENABLE_OPENCV", False), "available": importlib.util.find_spec("cv2") is not None},
        "pillow": {"enabled": _enabled("VIDEO_ENGINE_ENABLE_PILLOW", False), "available": importlib.util.find_spec("PIL") is not None},
        "libvips": {"enabled": _enabled("VIDEO_ENGINE_ENABLE_LIBVIPS", False), "available": shutil.which("vips") is not None},
        "rnnoise": {"enabled": _enabled("VIDEO_ENGINE_ENABLE_RNNOISE", False), "available": shutil.which("rnnoise_demo") is not None},
    }
