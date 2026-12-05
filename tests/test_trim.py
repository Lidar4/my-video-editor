"""Unit tests for the video trimming action."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from engine.ffmpeg import CommandError, CommandCancelledError, FFmpegManager
from engine.trim import TrimError, trim_video


class TrimTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.input = root / "input.mp4"
        self.output = root / "trimmed.mp4"
        self.input.write_bytes(b"input fixture")
        self.manager = Mock(spec=FFmpegManager)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_successful_trim_by_end(self) -> None:
        def run_ffmpeg(arguments, **kwargs):
            output = Path(arguments[-1])
            output.write_bytes(b"trimmed video bytes")
            return Mock(returncode=0)

        self.manager.run_ffmpeg.side_effect = run_ffmpeg
        with patch("engine.trim.probe_media", return_value={"duration": 30.0, "has_audio": True}):
            result = trim_video(self.input, self.output, self.manager, start=5, end=12)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output"], str(self.output))
        self.assertEqual(result["duration"], 7.0)
        self.assertGreater(result["file_size"], 0)
        args = self.manager.run_ffmpeg.call_args.args[0]
        self.assertIn("-c", args)
        self.assertIn("copy", args)
        self.assertIn("0:a?", args)
        self.assertIn("0:v?", args)

    def test_successful_trim_by_duration(self) -> None:
        def run_ffmpeg(arguments, **kwargs):
            Path(arguments[-1]).write_bytes(b"ok")

        self.manager.run_ffmpeg.side_effect = run_ffmpeg
        with patch("engine.trim.probe_media", return_value={"duration": 20.0, "has_audio": False}):
            result = trim_video(self.input, self.output, self.manager, start=2, duration=3)

        self.assertEqual(result["duration"], 3.0)
        self.assertEqual(result["status"], "completed")

    def test_rejects_zero_and_negative_values(self) -> None:
        with patch("engine.trim.probe_media", return_value={"duration": 20.0}):
            for kwargs in ({"start": 0, "duration": 2}, {"duration": 0}, {"end": -1}, {"start": -2, "end": 5}):
                with self.subTest(kwargs=kwargs):
                    with self.assertRaises(TrimError) as caught:
                        trim_video(self.input, self.output, self.manager, **kwargs)
                    self.assertEqual(caught.exception.code, "INVALID_PARAMETERS")

    def test_missing_input(self) -> None:
        with self.assertRaises(TrimError) as caught:
            trim_video(Path(self.tempdir.name) / "missing.mp4", self.output, self.manager, duration=2)
        self.assertEqual(caught.exception.code, "INVALID_INPUT")

    def test_rejects_out_of_range(self) -> None:
        with patch("engine.trim.probe_media", return_value={"duration": 10.0}):
            with self.assertRaises(TrimError) as caught:
                trim_video(self.input, self.output, self.manager, start=8, end=12)
        self.assertEqual(caught.exception.code, "OUT_OF_RANGE")

    def test_ffmpeg_failure_is_structured(self) -> None:
        self.manager.run_ffmpeg.side_effect = CommandError("COMMAND_FAILED", "FFmpeg failed", details="bad codec")
        with patch("engine.trim.probe_media", return_value={"duration": 20.0}):
            with self.assertRaises(TrimError) as caught:
                trim_video(self.input, self.output, self.manager, start=1, duration=2)
        self.assertEqual(caught.exception.code, "FFMPEG_FAILED")
        self.assertIn("bad codec", caught.exception.details)

    def test_cancellation_is_preserved(self) -> None:
        self.manager.run_ffmpeg.side_effect = CommandCancelledError("CANCELLED", "Cancelled")
        with patch("engine.trim.probe_media", return_value={"duration": 20.0}):
            with self.assertRaises(TrimError) as caught:
                trim_video(self.input, self.output, self.manager, duration=2)
        self.assertEqual(caught.exception.code, "CANCELLED")

    def test_output_must_be_created_and_nonempty(self) -> None:
        self.manager.run_ffmpeg.return_value = Mock(returncode=0)
        with patch("engine.trim.probe_media", return_value={"duration": 20.0}):
            with self.assertRaises(TrimError) as caught:
                trim_video(self.input, self.output, self.manager, duration=2)
        self.assertEqual(caught.exception.code, "OUTPUT_NOT_CREATED")


if __name__ == "__main__":
    unittest.main()
