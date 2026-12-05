"""Shared validation and execution helpers for local FFmpeg media operations."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Sequence

from engine.ffmpeg import FFmpegError, FFmpegManager


class MediaOperationError(RuntimeError):
    """Structured error raised by media processing modules."""

    def __init__(self, code: str, message: str, *, details: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, str | None]:
        return {"code": self.code, "message": self.message, "details": self.details}


def require_module_enabled(module: str) -> None:
    """Allow each processing family to be disabled without affecting others."""
    value = os.environ.get(f"VIDEO_ENGINE_ENABLE_{module.upper()}", "true").strip().lower()
    if value in {"0", "false", "no", "off"}:
        raise MediaOperationError("MODULE_DISABLED", f"The {module} processing module is disabled.")


def validate_paths(input_path: str | os.PathLike[str], output_path: str | os.PathLike[str]) -> tuple[Path, Path]:
    source = Path(input_path).expanduser()
    destination = Path(output_path).expanduser()
    if not source.exists() or not source.is_file():
        raise MediaOperationError("INVALID_INPUT", f"Input file does not exist or is not a regular file: {source}")
    try:
        if source.resolve() == destination.resolve():
            raise MediaOperationError("INVALID_OUTPUT", "Output path must differ from the input path.")
    except OSError as exc:
        raise MediaOperationError("INVALID_OUTPUT", "Could not resolve the input/output paths.", details=str(exc)) from exc
    return source, destination


def run_operation(
    manager: FFmpegManager,
    source: Path,
    destination: Path,
    arguments: Sequence[str | os.PathLike[str]],
    *,
    timeout: float | None = None,
    cancel_event: Any = None,
    progress_callback: Any = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Run FFmpeg safely and ensure a verified output or remove partial output."""
    if destination.exists() and not overwrite:
        raise MediaOperationError("OUTPUT_EXISTS", f"Output already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    existed_before = destination.exists()
    command = ["-y" if overwrite else "-n", "-v", "error", *arguments]
    try:
        manager.run_ffmpeg(
            command,
            timeout=timeout,
            cancel_event=cancel_event,
            progress_callback=progress_callback,
            progress=progress_callback is not None,
        )
        if not destination.is_file() or destination.stat().st_size <= 0:
            raise MediaOperationError("OUTPUT_NOT_CREATED", "FFmpeg finished without producing a non-empty output file.")
        return {
            "status": "completed",
            "input": str(source),
            "output": str(destination),
            "file_size": destination.stat().st_size,
        }
    except FFmpegError as exc:
        if not existed_before:
            destination.unlink(missing_ok=True)
        code = "FFMPEG_FAILED" if exc.code == "COMMAND_FAILED" else exc.code
        raise MediaOperationError(code, exc.message, details=exc.details) from exc
    except OSError as exc:
        if not existed_before:
            destination.unlink(missing_ok=True)
        raise MediaOperationError("OUTPUT_IO_ERROR", "Could not create or inspect the output file.", details=str(exc)) from exc
    except BaseException:
        if not existed_before:
            destination.unlink(missing_ok=True)
        raise


def finite_number(value: float, name: str, low: float, high: float) -> float:
    import math

    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise MediaOperationError("INVALID_PARAMETERS", f"{name} must be a finite number.")
    number = float(value)
    if number < low or number > high:
        raise MediaOperationError("INVALID_PARAMETERS", f"{name} must be between {low:g} and {high:g}.")
    return number
