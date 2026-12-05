"""Safe, cancellable subprocess management for FFmpeg and FFprobe.

The manager handles only command output and media metadata; it never reads video
payloads into Python. Pass FFmpeg input/output paths as separate command
arguments. Executable paths may be set explicitly or via VIDEO_ENGINE_FFMPEG and
VIDEO_ENGINE_FFPROBE, which is useful for Android builds with bundled binaries.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

ProgressCallback = Callable[[dict[str, str]], None]


class FFmpegError(RuntimeError):
    """Base error with a stable machine-readable code and optional diagnostics."""

    def __init__(self, code: str, message: str, *, details: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, str | None]:
        """Return a JSON-serializable representation of this error."""
        return {"code": self.code, "message": self.message, "details": self.details}


class DependencyError(FFmpegError):
    """Raised when an FFmpeg or FFprobe executable cannot be found or run."""

    def __init__(self, executable: str, message: str, *, details: str | None = None) -> None:
        super().__init__("DEPENDENCY_MISSING", message, details=details)
        self.executable = executable


class CommandError(FFmpegError):
    """Raised when an external command fails or cannot be started."""


class CommandTimeoutError(FFmpegError):
    """Raised when an external command exceeds its configured time limit."""


class CommandCancelledError(FFmpegError):
    """Raised when a caller requests cancellation of a running command."""


@dataclass(frozen=True)
class CommandResult:
    """Captured result of a completed FFmpeg/FFprobe command."""

    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    elapsed_seconds: float


@dataclass(frozen=True)
class Executable:
    """Resolved executable path and its reported version line."""

    path: str
    version: str


class FFmpegManager:
    """Discover and execute FFmpeg tools without invoking a shell.

    Args:
        ffmpeg_path: Explicit FFmpeg executable path or command name. If omitted,
            VIDEO_ENGINE_FFMPEG is checked before PATH discovery.
        ffprobe_path: Explicit FFprobe executable path or command name. If omitted,
            VIDEO_ENGINE_FFPROBE is checked before PATH discovery.
        timeout: Default timeout in seconds for commands and version checks.
        terminate_grace: Seconds to wait after terminate before force-killing.

    Raises:
        DependencyError: If either executable is unavailable or cannot report a
            version. For Android, set the explicit paths or the environment
            variables to the packaged executable locations.
        ValueError: If timeout or terminate_grace is not positive.
    """

    _STDERR_LIMIT = 1024 * 1024

    def __init__(
        self,
        ffmpeg_path: str | os.PathLike[str] | None = None,
        ffprobe_path: str | os.PathLike[str] | None = None,
        *,
        timeout: float = 3600,
        terminate_grace: float = 2.0,
    ) -> None:
        if timeout <= 0 or terminate_grace <= 0:
            raise ValueError("timeout and terminate_grace must be positive")
        self.timeout = float(timeout)
        self.terminate_grace = float(terminate_grace)
        self.ffmpeg = self._discover("ffmpeg", ffmpeg_path, "VIDEO_ENGINE_FFMPEG")
        self.ffprobe = self._discover("ffprobe", ffprobe_path, "VIDEO_ENGINE_FFPROBE")

    @staticmethod
    def _resolve(name: str, configured: str | os.PathLike[str] | None, env_name: str) -> str | None:
        candidate = os.fspath(configured) if configured is not None else os.environ.get(env_name)
        if candidate:
            # Accept a command name as well as a path. Explicit paths are checked
            # directly so Android's app-private executable directories work.
            if os.path.dirname(candidate):
                path = Path(candidate).expanduser()
                return str(path.resolve()) if path.is_file() and os.access(path, os.X_OK) else None
            return shutil.which(candidate)
        return shutil.which(name)

    def _discover(
        self, name: str, configured: str | os.PathLike[str] | None, env_name: str
    ) -> Executable:
        resolved = self._resolve(name, configured, env_name)
        if resolved is None:
            requested = os.fspath(configured) if configured is not None else os.environ.get(env_name)
            hint = f"Configured {name} executable {requested!r} was not found or is not executable." if requested else f"{name} was not found on PATH."
            raise DependencyError(
                name,
                f"Required dependency {name} is unavailable. {hint} Install FFmpeg or configure {env_name} (or pass {name}_path).",
            )
        try:
            completed = subprocess.run(
                [resolved, "-version"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=min(self.timeout, 15.0),
                check=False,
                shell=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise DependencyError(name, f"Unable to run {name} at {resolved!r}.", details=str(exc)) from exc
        if completed.returncode != 0:
            diagnostic = (completed.stderr or completed.stdout).strip()
            raise DependencyError(
                name,
                f"{resolved!r} did not successfully report a version (exit {completed.returncode}).",
                details=diagnostic[-self._STDERR_LIMIT :] or None,
            )
        version = next((line.strip() for line in completed.stdout.splitlines() if line.strip()), "")
        if not version:
            raise DependencyError(name, f"{resolved!r} returned an empty version response.")
        return Executable(resolved, version)

    def run_ffmpeg(
        self,
        arguments: Sequence[str | os.PathLike[str]],
        *,
        timeout: float | None = None,
        cancel_event: threading.Event | None = None,
        progress_callback: ProgressCallback | None = None,
        progress: bool = False,
    ) -> CommandResult:
        """Run FFmpeg with arguments (excluding the executable).

        When ``progress`` is true, ``-progress pipe:1 -nostats`` is added and
        newline-delimited key/value progress records are sent to the callback.
        Cancellation is cooperative via ``threading.Event``; the process is
        terminated and then killed if it does not exit within terminate_grace.
        """
        args = [os.fspath(item) for item in arguments]
        if progress:
            args = ["-nostats", "-progress", "pipe:1", *args]
        return self._execute(self.ffmpeg.path, args, timeout, cancel_event, progress_callback if progress else None)

    def run_ffprobe(
        self,
        arguments: Sequence[str | os.PathLike[str]],
        *,
        timeout: float | None = None,
        cancel_event: threading.Event | None = None,
    ) -> CommandResult:
        """Run FFprobe with arguments (excluding the executable)."""
        return self._execute(
            self.ffprobe.path,
            [os.fspath(item) for item in arguments],
            timeout,
            cancel_event,
            None,
        )

    def _execute(
        self,
        executable: str,
        arguments: list[str],
        timeout: float | None,
        cancel_event: threading.Event | None,
        progress_callback: ProgressCallback | None,
    ) -> CommandResult:
        limit = self.timeout if timeout is None else float(timeout)
        if limit <= 0:
            raise ValueError("timeout must be positive")
        command = [executable, *arguments]
        started = time.monotonic()
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                shell=False,
            )
        except OSError as exc:
            raise CommandError("PROCESS_START_FAILED", f"Could not start {executable!r}.", details=str(exc)) from exc

        lines: queue.Queue[str | None] = queue.Queue()
        stdout_parts: list[str] = []
        stderr_parts: list[str] = []
        stderr_size = 0

        def read_stdout() -> None:
            assert process.stdout is not None
            try:
                for line in process.stdout:
                    lines.put(line)
            finally:
                lines.put(None)

        def read_stderr() -> None:
            nonlocal stderr_size
            assert process.stderr is not None
            for line in process.stderr:
                encoded_size = len(line.encode("utf-8", errors="replace"))
                if stderr_size < self._STDERR_LIMIT:
                    stderr_parts.append(line[: max(0, self._STDERR_LIMIT - stderr_size)])
                    stderr_size += encoded_size

        stdout_thread = threading.Thread(target=read_stdout, daemon=True)
        stderr_thread = threading.Thread(target=read_stderr, daemon=True)
        stdout_thread.start()
        stderr_thread.start()
        progress_record: dict[str, str] = {}
        timed_out = False
        cancelled = False
        stdout_closed = False

        while not stdout_closed:
            elapsed = time.monotonic() - started
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                self._stop(process)
            elif elapsed >= limit:
                timed_out = True
                self._stop(process)
            try:
                line = lines.get(timeout=0.05)
            except queue.Empty:
                if process.poll() is not None and not stdout_thread.is_alive():
                    stdout_closed = True
                continue
            if line is None:
                stdout_closed = True
                continue
            stdout_parts.append(line)
            if progress_callback is not None:
                key, separator, value = line.rstrip("\r\n").partition("=")
                if separator:
                    progress_record[key] = value
                    if key == "progress":
                        progress_callback(dict(progress_record))
                        progress_record.clear()

        stdout_thread.join(timeout=self.terminate_grace)
        stderr_thread.join(timeout=self.terminate_grace)
        if process.poll() is None:
            self._stop(process)
        returncode = process.wait()
        result = CommandResult(
            args=tuple(command),
            returncode=returncode,
            stdout="".join(stdout_parts),
            stderr="".join(stderr_parts),
            elapsed_seconds=time.monotonic() - started,
        )
        if cancelled:
            raise CommandCancelledError("CANCELLED", "FFmpeg command was cancelled.", details=result.stderr[-self._STDERR_LIMIT :] or None)
        if timed_out:
            raise CommandTimeoutError("TIMEOUT", f"Command exceeded its {limit:g}-second timeout.", details=result.stderr[-self._STDERR_LIMIT :] or None)
        if returncode != 0:
            raise CommandError(
                "COMMAND_FAILED",
                f"Command exited with status {returncode}.",
                details=result.stderr[-self._STDERR_LIMIT :] or result.stdout[-self._STDERR_LIMIT :] or None,
            )
        return result

    def _stop(self, process: subprocess.Popen[str]) -> None:
        """Terminate a process, escalating to kill after the grace period."""
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=self.terminate_grace)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
