# Standalone Video Engine

A reusable, offline-first media-processing Python package powered by FFmpeg and FFprobe. This repository contains the engine, its tests, and engine documentation only; it is not a web editor or UI application.

## Requirements

- Python 3.10+
- FFmpeg and FFprobe installed and available on `PATH`, or explicit executable paths supplied to `FFmpegManager`.

No third-party Python runtime dependencies are required by the current engine modules.

## Install from source

```bash
python -m pip install .
```

## Quick start

```python
from engine.ffmpeg import FFmpegManager
from engine.probe import probe_media
from engine.trim import trim_video
from engine.video import process_video
from engine.audio import process_audio
from engine.image import process_image

manager = FFmpegManager()
metadata = probe_media("input.mp4", manager)
trimmed = trim_video("input.mp4", "trimmed.mp4", manager, start=2, duration=5)
```

Each operation returns structured metadata and uses FFmpeg subprocesses; media payloads are not loaded into Python memory. Commands are passed as argument arrays, not through a shell.

## Modules

- `engine.ffmpeg`: executable discovery, safe subprocess execution, progress, timeout and cancellation.
- `engine.probe`: media metadata inspection through FFprobe.
- `engine.trim`: video trimming.
- `engine.video`: video transcode, bounded color adjustments and resize.
- `engine.audio`: audio conversion, noise reduction, speed and pitch controls.
- `engine.image`: image conversion, resize and classic sharpening/color operations.
- `engine.analysis`: media and audio-level analysis.
- `engine.capabilities`: local capability and optional-adapter status.
- `engine.media_common`: shared validation and output handling.

## Configuration

- `VIDEO_ENGINE_FFMPEG`: optional path/name for FFmpeg.
- `VIDEO_ENGINE_FFPROBE`: optional path/name for FFprobe.
- `VIDEO_ENGINE_ENABLE_VIDEO=false`: disable video operations.
- `VIDEO_ENGINE_ENABLE_AUDIO=false`: disable audio operations.
- `VIDEO_ENGINE_ENABLE_IMAGE=false`: disable image operations.

Optional adapter flags are documented in [docs/MEDIA_ENGINE_INTEGRATIONS.md](docs/MEDIA_ENGINE_INTEGRATIONS.md). Detection of an optional dependency does not mean an adapter is implemented.

## Tests

```bash
python -m unittest discover -s tests -v
```

Unit tests mock FFmpeg processes. They validate command construction and error handling, but do not replace integration tests against the actual FFmpeg build and codecs on the target platform.

## Android and other applications

The engine is currently a Python/FFmpeg package, not an Android SDK or browser/WASM engine. An Android app can integrate it only through a suitable packaged Python/native runtime or a separately deployed worker/service, with FFmpeg binaries built for the target ABI. Do not assume desktop FFmpeg executables can run on Android.

## Releases

Tagged source releases can be downloaded from GitHub Releases. A source ZIP is not a prebuilt Android binary; platform-specific runtime bundles must be built and tested separately.
