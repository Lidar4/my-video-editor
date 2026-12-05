"""Unit tests for FFprobe media inspection."""

import json
import tempfile
import unittest
from pathlib import Path

from unittest.mock import Mock

from engine.ffmpeg import CommandError, DependencyError, FFmpegManager
from engine.probe import MediaProbeError, probe_media


class ProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.input = Path(self.tempdir.name) / "input.mp4"
        self.input.write_bytes(b"not loaded; fake probe fixture")
        self.manager = Mock(spec=FFmpegManager)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def metadata_result(self, payload: dict) -> Mock:
        result = Mock()
        result.stdout = json.dumps(payload)
        result.stderr = ""
        return result

    def test_extracts_complete_media_metadata(self) -> None:
        self.manager.run_ffprobe.return_value = self.metadata_result({
            "format": {"duration": "12.500", "size": str(self.input.stat().st_size)},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1280,
                    "height": 720,
                    "avg_frame_rate": "30000/1001",
                    "pix_fmt": "yuv420p",
                    "duration": "12.500",
                },
                {"codec_type": "audio", "codec_name": "aac"},
            ],
        })

        media = probe_media(self.input, self.manager)

        self.assertEqual(media["duration"], 12.5)
        self.assertEqual(media["width"], 1280)
        self.assertEqual(media["height"], 720)
        self.assertAlmostEqual(media["frame_rate"], 29.97002997, places=6)
        self.assertEqual(media["video_codec"], "h264")
        self.assertEqual(media["audio_codec"], "aac")
        self.assertTrue(media["has_audio"])
        self.assertEqual(media["file_size"], self.input.stat().st_size)
        self.assertEqual(media["pixel_format"], "yuv420p")

    def test_missing_input_is_rejected(self) -> None:
        with self.assertRaises(MediaProbeError) as caught:
            probe_media(Path(self.tempdir.name) / "missing.mp4", self.manager)
        self.assertEqual(caught.exception.code, "INVALID_INPUT")
        self.manager.run_ffprobe.assert_not_called()

    def test_no_video_stream_is_invalid_video(self) -> None:
        self.manager.run_ffprobe.return_value = self.metadata_result({
            "format": {"duration": "2"},
            "streams": [{"codec_type": "audio", "codec_name": "aac"}],
        })

        with self.assertRaises(MediaProbeError) as caught:
            probe_media(self.input, self.manager)
        self.assertEqual(caught.exception.code, "INVALID_VIDEO")

    def test_ffprobe_command_error_is_translated(self) -> None:
        self.manager.run_ffprobe.side_effect = CommandError(
            "COMMAND_FAILED",
            "Command exited with status 1.",
            details="Invalid data found",
        )

        with self.assertRaises(MediaProbeError) as caught:
            probe_media(self.input, self.manager)
        self.assertEqual(caught.exception.code, "INVALID_VIDEO")
        self.assertIn("could not read", caught.exception.message)

    def test_dependency_error_is_preserved(self) -> None:
        self.manager.run_ffprobe.side_effect = DependencyError("ffprobe", "FFprobe unavailable")

        with self.assertRaises(MediaProbeError) as caught:
            probe_media(self.input, self.manager)
        self.assertEqual(caught.exception.code, "DEPENDENCY_MISSING")

    def test_malformed_json_is_invalid_video(self) -> None:
        result = Mock(stdout="not json", stderr="")
        self.manager.run_ffprobe.return_value = result

        with self.assertRaises(MediaProbeError) as caught:
            probe_media(self.input, self.manager)
        self.assertEqual(caught.exception.code, "INVALID_VIDEO")

    def test_ffprobe_arguments_are_metadata_only(self) -> None:
        self.manager.run_ffprobe.return_value = self.metadata_result({
            "streams": [{"codec_type": "video", "codec_name": "h264", "width": 640, "height": 360}],
        })

        probe_media(self.input, self.manager)

        args = self.manager.run_ffprobe.call_args.args[0]
        self.assertIn("json", args)
        self.assertIn("format=duration,size", " ".join(args))
        self.assertIn(str(self.input), args)


if __name__ == "__main__":
    unittest.main()
