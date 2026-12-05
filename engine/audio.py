"""FFmpeg-backed audio cleanup, speed/pitch control, and conversion."""

from __future__ import annotations

import os
import threading
from typing import Any, Callable

from engine.ffmpeg import FFmpegManager
from engine.media_common import MediaOperationError, finite_number, require_module_enabled, run_operation, validate_paths

_AUDIO_CODECS = {"aac": "aac", "opus": "libopus", "mp3": "libmp3lame", "flac": "flac", "wav": "pcm_s16le"}


def process_audio(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    manager: FFmpegManager,
    *,
    noise_reduction_db: float = 0.0,
    speed: float = 1.0,
    pitch_semitones: float = 0.0,
    audio_codec: str = "aac",
    timeout: float | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Callable[[dict[str, str]], None] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Reduce noise with FFmpeg's afftdn and adjust playback speed/pitch.

    Noise reduction is disabled when its value is zero. Pitch is shifted by
    resampling and compensated with atempo, so the requested overall speed is
    maintained. Codec support depends on the FFmpeg build.
    """
    require_module_enabled("audio")
    source, destination = validate_paths(input_path, output_path)
    noise_reduction_db = finite_number(noise_reduction_db, "noise_reduction_db", 0.0, 40.0)
    speed = finite_number(speed, "speed", 0.25, 4.0)
    pitch_semitones = finite_number(pitch_semitones, "pitch_semitones", -12.0, 12.0)
    if audio_codec not in _AUDIO_CODECS:
        raise MediaOperationError("INVALID_PARAMETERS", "Unsupported audio codec selection.")

    filters: list[str] = []
    if noise_reduction_db > 0:
        # afftdn nf is the noise floor in dB; clamp the user-facing reduction
        # to a conservative, supported range to avoid excessive artifacts.
        filters.append(f"afftdn=nf={-min(noise_reduction_db, 40.0):.6g}")
    if speed != 1.0 or pitch_semitones != 0.0:
        factor = 2.0 ** (pitch_semitones / 12.0)
        filters.extend([f"asetrate=sample_rate*{factor:.9g}", "aresample=sample_rate"])
        filters.extend(_atempo_chain(speed / factor))

    args: list[str | os.PathLike[str]] = ["-i", source, "-map", "0:a:0", "-vn"]
    if filters:
        args.extend(["-af", ",".join(filters)])
    args.extend(["-c:a", _AUDIO_CODECS[audio_codec], destination])
    result = run_operation(manager, source, destination, args, timeout=timeout, cancel_event=cancel_event,
                           progress_callback=progress_callback, overwrite=overwrite)
    result["audio_codec"] = audio_codec
    result["filters"] = filters
    return result


def _atempo_chain(factor: float) -> list[str]:
    """Split tempo ratios into FFmpeg's portable 0.5–2.0 atempo range."""
    chain: list[str] = []
    while factor > 2.0:
        chain.append("atempo=2")
        factor /= 2.0
    while factor < 0.5:
        chain.append("atempo=0.5")
        factor /= 0.5
    chain.append(f"atempo={factor:.9g}")
    return chain
