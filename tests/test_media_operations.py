"""Tests for the modular FFmpeg processing operations."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from engine.audio import _atempo_chain, process_audio
from engine.capabilities import detect_engines
from engine.ffmpeg import CommandError, FFmpegManager
from engine.image import process_image
from engine.media_common import MediaOperationError
from engine.video import process_video


class MediaOperationTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.source = root / "input.mp4"
        self.source.write_bytes(b"fixture")
        self.output = root / "output.mp4"
        self.manager = Mock(spec=FFmpegManager)

    def tearDown(self):
        self.tempdir.cleanup()

    def create_output(self, args, **kwargs):
        Path(args[-1]).write_bytes(b"output")
        return Mock(returncode=0)

    def test_video_uses_validated_color_and_scale_filters(self):
        self.manager.run_ffmpeg.side_effect = self.create_output
        result = process_video(self.source, self.output, self.manager, brightness=0.1, saturation=1.2,
                               max_width=1280, max_height=720)
        args = self.manager.run_ffmpeg.call_args.args[0]
        self.assertIn("eq=brightness=0.1:contrast=1:saturation=1.2:gamma=1", args)
        self.assertIn("scale=w=1280:h=720:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos", args)
        self.assertEqual(result["status"], "completed")

    def test_video_rejects_filter_injection_and_invalid_codec(self):
        with self.assertRaises(MediaOperationError):
            process_video(self.source, self.output, self.manager, brightness=float("nan"))
        with self.assertRaises(MediaOperationError):
            process_video(self.source, self.output, self.manager, video_codec="custom;rm")
        self.manager.run_ffmpeg.assert_not_called()

    def test_audio_noise_reduction_and_speed_pitch(self):
        self.manager.run_ffmpeg.side_effect = self.create_output
        process_audio(self.source, self.output, self.manager, noise_reduction_db=18, speed=1.5, pitch_semitones=3)
        args = self.manager.run_ffmpeg.call_args.args[0]
        filters = args[args.index("-af") + 1]
        self.assertIn("afftdn=nf=-18", filters)
        self.assertIn("asetrate=sample_rate*", filters)
        self.assertIn("atempo=", filters)

    def test_atempo_ratios_are_split_into_supported_stages(self):
        self.assertEqual(_atempo_chain(4), ["atempo=2", "atempo=2"])
        self.assertEqual(_atempo_chain(0.25), ["atempo=0.5", "atempo=0.5"])

    def test_image_resize_sharpen_and_extension_validation(self):
        self.manager.run_ffmpeg.side_effect = self.create_output
        image_input = Path(self.tempdir.name) / "photo.png"
        image_output = Path(self.tempdir.name) / "photo.webp"
        image_input.write_bytes(b"image")
        result = process_image(image_input, image_output, self.manager, max_dimension=1200, sharpen=0.5)
        args = self.manager.run_ffmpeg.call_args.args[0]
        self.assertIn("unsharp=5:5:0.5:5:5:0", args)
        self.assertEqual(result["processing"], "lanczos-resize-and-classic-filters")
        with self.assertRaises(MediaOperationError):
            process_image(image_input, Path(self.tempdir.name) / "photo.exe", self.manager)

    def test_existing_output_protected_and_disabled_module(self):
        self.output.write_bytes(b"keep")
        with self.assertRaises(MediaOperationError) as caught:
            process_video(self.source, self.output, self.manager)
        self.assertEqual(caught.exception.code, "OUTPUT_EXISTS")
        with patch.dict(os.environ, {"VIDEO_ENGINE_ENABLE_AUDIO": "false"}):
            with self.assertRaises(MediaOperationError) as caught:
                process_audio(self.source, Path(self.tempdir.name) / "audio.aac", self.manager)
        self.assertEqual(caught.exception.code, "MODULE_DISABLED")

    def test_failed_ffmpeg_removes_partial_output(self):
        def fail_after_partial(args, **kwargs):
            Path(args[-1]).write_bytes(b"partial")
            raise CommandError("COMMAND_FAILED", "failed", details="encoder error")
        self.manager.run_ffmpeg.side_effect = fail_after_partial
        with self.assertRaises(MediaOperationError) as caught:
            process_video(self.source, self.output, self.manager)
        self.assertEqual(caught.exception.code, "FFMPEG_FAILED")
        self.assertFalse(self.output.exists())

    def test_capability_report_is_local_and_modules_are_independent(self):
        with patch.dict(os.environ, {"VIDEO_ENGINE_ENABLE_IMAGE": "false", "VIDEO_ENGINE_ENABLE_AUDIO": "true"}):
            status = detect_engines()
        self.assertFalse(status["image"]["enabled"])
        self.assertTrue(status["audio"]["enabled"])
        self.assertFalse(status["gstreamer"]["enabled"])


if __name__ == "__main__":
    unittest.main()
