"""Unit tests for FFmpeg process management."""

import os
import subprocess
import unittest
from unittest.mock import patch

from engine.ffmpeg import (
    CommandCancelledError,
    CommandError,
    CommandTimeoutError,
    DependencyError,
    FFmpegManager,
)


class FakeProcess:
    def __init__(self, *, stdout: str = "", stderr: str = "", returncode: int = 0) -> None:
        self.stdout = stdout.splitlines(keepends=True)
        self.stderr = stderr.splitlines(keepends=True)
        self.returncode = returncode
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode if self.returncode is not None else None

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = -15 if self.terminated else -9
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9


class FFmpegManagerTests(unittest.TestCase):
    def manager(self) -> FFmpegManager:
        with patch("engine.ffmpeg.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), patch(
            "engine.ffmpeg.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, "ffmpeg version test\n", ""),
        ):
            return FFmpegManager(timeout=5)

    def test_discovers_both_tools_and_verifies_versions(self) -> None:
        with patch("engine.ffmpeg.shutil.which", side_effect=lambda name: f"/tools/{name}") as which, patch(
            "engine.ffmpeg.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, "tool version 1\n", ""),
        ) as run:
            manager = FFmpegManager()
        self.assertEqual(manager.ffmpeg.path, "/tools/ffmpeg")
        self.assertEqual(manager.ffprobe.path, "/tools/ffprobe")
        self.assertEqual(which.call_count, 2)
        self.assertEqual(run.call_count, 2)
        self.assertTrue(all(call.kwargs["shell"] is False for call in run.call_args_list))

    def test_missing_dependency_has_clear_error(self) -> None:
        with patch("engine.ffmpeg.shutil.which", return_value=None):
            with self.assertRaises(DependencyError) as caught:
                FFmpegManager()
        self.assertEqual(caught.exception.code, "DEPENDENCY_MISSING")
        self.assertIn("Install FFmpeg", caught.exception.message)

    def test_custom_path_is_used(self) -> None:
        with patch("engine.ffmpeg.FFmpegManager._resolve", side_effect=["/custom/ffmpeg", "/custom/ffprobe"]), patch(
            "engine.ffmpeg.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, "tool version custom\n", ""),
        ):
            manager = FFmpegManager(ffmpeg_path="/custom/ffmpeg", ffprobe_path="/custom/ffprobe")
        self.assertEqual(manager.ffmpeg.path, "/custom/ffmpeg")
        self.assertEqual(manager.ffprobe.path, "/custom/ffprobe")

    def test_ffmpeg_progress_and_arguments_are_passed_as_list(self) -> None:
        manager = self.manager()
        fake = FakeProcess(stdout="frame=10\nout_time=00:00:01.0\nprogress=continue\nprogress=end\n")
        callback_records = []
        with patch("engine.ffmpeg.subprocess.Popen", return_value=fake) as popen:
            result = manager.run_ffmpeg(["-i", "input file.mp4", "output file.mp4"], progress=True, progress_callback=callback_records.append)
        command = popen.call_args.args[0]
        self.assertIsInstance(command, list)
        self.assertIn("pipe:1", command)
        self.assertIn("input file.mp4", command)
        self.assertFalse(popen.call_args.kwargs["shell"])
        self.assertEqual(callback_records[0]["progress"], "continue")
        self.assertEqual(callback_records[1]["progress"], "end")
        self.assertIn("frame=10", result.stdout)

    def test_ffprobe_success_captures_metadata(self) -> None:
        manager = self.manager()
        fake = FakeProcess(stdout='{"streams": []}\n')
        with patch("engine.ffmpeg.subprocess.Popen", return_value=fake):
            result = manager.run_ffprobe(["-v", "error", "input.mp4"])
        self.assertIn('"streams"', result.stdout)

    def test_nonzero_exit_has_structured_error(self) -> None:
        manager = self.manager()
        with patch("engine.ffmpeg.subprocess.Popen", return_value=FakeProcess(stderr="bad input\n", returncode=2)):
            with self.assertRaises(CommandError) as caught:
                manager.run_ffmpeg(["-i", "bad.mp4"])
        self.assertEqual(caught.exception.code, "COMMAND_FAILED")
        self.assertIn("bad input", caught.exception.details)
        self.assertEqual(caught.exception.as_dict()["code"], "COMMAND_FAILED")

    def test_cancelled_event_terminates_process(self) -> None:
        manager = self.manager()
        fake = FakeProcess()
        event = __import__("threading").Event()
        event.set()
        with patch("engine.ffmpeg.subprocess.Popen", return_value=fake):
            with self.assertRaises(CommandCancelledError):
                manager.run_ffmpeg(["-i", "input.mp4"], cancel_event=event)
        self.assertTrue(fake.terminated)

    def test_timeout_error(self) -> None:
        manager = self.manager()
        fake = FakeProcess()
        original_monotonic = __import__("time").monotonic
        ticks = iter([100.0, 100.0, 102.0, 102.0, 102.0, 102.0])
        with patch("engine.ffmpeg.subprocess.Popen", return_value=fake), patch(
            "engine.ffmpeg.time.monotonic", side_effect=lambda: next(ticks, 102.0)
        ):
            with self.assertRaises(CommandTimeoutError):
                manager.run_ffmpeg(["-i", "input.mp4"], timeout=1)

    def test_bad_timeout_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.manager().run_ffmpeg([], timeout=0)


if __name__ == "__main__":
    unittest.main()
