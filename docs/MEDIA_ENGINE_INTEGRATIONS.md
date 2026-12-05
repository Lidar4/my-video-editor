# Standalone media engine: integrations and operating notes

The existing Python engine is a small local FFmpeg/FFprobe subprocess layer (`engine/ffmpeg.py`, `probe.py`, `trim.py`) alongside a statically exported Next.js prototype. It is not currently an Android/Gradle app and its browser renderer does not invoke this Python engine. This extension preserves the existing trim API and uses FFmpeg as the single processing backend; it adds no mandatory Python or JavaScript packages, services, model downloads, database UI, or frontend changes.

## Integration plan and current implementation

1. Keep the existing safe `FFmpegManager` and FFprobe metadata boundary.
2. Add independent video, audio, image, and analysis modules using FFmpeg filters/encoders that are selected through validated arguments (no shell, no arbitrary filter strings).
3. Detect optional engines without importing heavy packages or fetching binaries/models. Each module has an environment feature switch; optional engines stay disabled until a separately reviewed adapter is added.
4. Add unit tests around filter/codec arguments, validation, disabled modules, process errors, and output verification. Tests use mocks; actual codec support is determined by the user's FFmpeg build.

## Added operations

- `engine.video.process_video`: color adjustments (brightness, contrast, saturation, gamma), Lanczos resizing, codec conversion, cancellation, progress, and structured errors.
- `engine.image.process_image`: image format conversion, resize/downscale or conventional Lanczos enlargement, color adjustments, and sharpening. This is not AI enhancement.
- `engine.audio.process_audio`: FFmpeg `afftdn` noise suppression, speed and pitch adjustment, and audio format conversion. Pitch shift uses resampling plus `atempo` compensation. Noise reduction can alter audio quality.
- `engine.analysis.analyze_video`: existing FFprobe stream metadata plus FFmpeg `volumedetect` mean/peak levels when an audio stream exists.
- `engine.capabilities.detect_engines`: local availability/enabled-state report; no network activity or implicit package loading.

All processing is offline once FFmpeg/FFprobe are installed. Set `VIDEO_ENGINE_FFMPEG` and `VIDEO_ENGINE_FFPROBE` for explicit executable paths. Video, audio, image modules default on and can each be disabled with `VIDEO_ENGINE_ENABLE_VIDEO=false`, `VIDEO_ENGINE_ENABLE_AUDIO=false`, or `VIDEO_ENGINE_ENABLE_IMAGE=false`. Optional adapter flags `VIDEO_ENGINE_ENABLE_GSTREAMER`, `..._OPENCV`, `..._PILLOW`, `..._LIBVIPS`, and `..._RNNOISE` default off; detection does not mean an operation is implemented by those libraries. Unsupported filters/codecs fail clearly through FFmpeg's structured error. Write outputs to a different file; existing outputs are rejected unless `overwrite=True`. Failed runs remove newly-created partial outputs.

```python
from engine.ffmpeg import FFmpegManager
from engine.video import process_video

manager = FFmpegManager()  # requires ffmpeg and ffprobe on PATH
result = process_video("input.mp4", "output.mp4", manager,
                       brightness=0.05, saturation=1.15,
                       max_width=1920, max_height=1080)
```

Run the engine tests with `python -m unittest discover -s tests -v`. Existing `pnpm test`, `pnpm typecheck`, and `pnpm build` validate the frontend, which is intentionally not connected to the Python worker in this branch.

## Project evaluation (checked 2026-12-05)

Repository activity refers to upstream GitHub commit timestamps observed during evaluation, not a guarantee of future support. The GitHub root license is not a substitute for checking each compiled distribution, optional plugin, transitive dependency, codec, or model artifact. No upstream code, binary, Python package, native library, or weights are bundled by this change.

| Project | Official GitHub repository | Maintenance / license | Dependencies, Android and integration assessment |
|---|---|---|---|
| FFmpeg | [FFmpeg/FFmpeg](https://github.com/FFmpeg/FFmpeg) | Active upstream mirror. Predominantly LGPL-2.1-or-later; optional components/build configurations are GPL, and external codec libraries may have separate terms. | C toolchain for source build; command-line binaries are simplest for this Python engine. Android is possible with NDK-built per-ABI binaries or JNI builds, but binary configuration, codec patent considerations, and corresponding-source obligations must be audited for the exact build. Existing executable discovery works with Android app-private paths where process execution is permitted. Retained as primary and sole implemented media backend. |
| GStreamer | [GStreamer/gstreamer](https://github.com/GStreamer/gstreamer) | Active; multi-module/plugin licensing, mostly LGPL for core with plugin and dependency exceptions including GPL/A(GPL) components. | GLib/Meson/Ninja plus selected plugin/dependency builds; cross-compiling for Android requires NDK and API 28+ according to its cross-build notes. Large plugin/dependency footprint duplicates FFmpeg's role. Not integrated. Audit each selected plugin and binary separately before distribution. |
| AndroidX Media3 Transformer | [androidx/media](https://github.com/androidx/media) | Active AndroidX project, Apache-2.0. | Android Gradle/Java/Kotlin library from Google Maven; Android-native and suitable for Android video editing/transforms. Not a drop-in backend for this repository's Python subprocess engine or static web app, and would duplicate the mandated FFmpeg role. No Android app/build files exist here; documented as a future host-app adapter, not added. |
| OpenCV | [opencv/opencv](https://github.com/opencv/opencv) | Active, Apache-2.0 for OpenCV code; third-party modules/dependencies and prebuilt artifacts need separate review. | C++ build or platform-specific bindings/wheels, native ABI packaging and memory costs. Android SDK/NDK support exists but adds a significant native footprint. Not added; FFmpeg filters cover this slice without a new dependency. |
| Pillow | [python-pillow/Pillow](https://github.com/python-pillow/Pillow) | Active, MIT-CMU (repo's license text); image codec libraries used by a particular build have separate licenses. | Python package with native codec dependencies in common builds. No Android-native integration in this repository; not needed for image transforms exposed through FFmpeg. Not added. |
| libvips | [libvips/libvips](https://github.com/libvips/libvips) | Active, LGPL-2.1-or-later; bundled foreign/image codecs can carry additional licenses. | C library and a broad dependency graph; memory-efficient for very large images, but native Android cross-build and per-codec packaging add complexity. Not added because FFmpeg provides the needed image path here. |
| RNNoise | [xiph/rnnoise](https://github.com/xiph/rnnoise) | Active, BSD-3-Clause. | Small C library; build/integration requires native wrapper/FFmpeg filter support or a separately compiled adapter. No bundled model: its trained network parameters are part of upstream source/artifacts and would need their own provenance/license review. Not wired in; implemented noise reduction uses FFmpeg `afftdn` instead. |
| SoundTouch | [rspeyer/soundtouch](https://github.com/rspeyer/soundtouch) | This repository is an old iOS-oriented mirror (last upstream push shown in repository metadata: 2016), LGPL-2.1; do not treat it as the canonical maintained upstream. | C++ build and native bindings required. Not added. The implemented audio speed/pitch functions use FFmpeg filters; choose a current canonical upstream and review its exact source before adopting SoundTouch. |
| WebRTC Audio Processing | [webrtc-mirror/webrtc](https://github.com/webrtc-mirror/webrtc) (mirror, not the authoritative Chromium development repository) | Mirror activity is not a reliable indication of upstream support; repository metadata reports no recognized SPDX license. WebRTC source has third-party notices and requires a component-level audit. | Large GN/Ninja C++ build, platform wrappers and Android NDK integration; unsuitable as an accidental dependency. Not added. |
| Real-ESRGAN | [xinntao/Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) | Active-ish upstream (last repository push shown: 2024); BSD-3-Clause for repository code. | Python/PyTorch and BasicSR-family dependencies are heavyweight; ONNX/native runtimes require additional Android integration. Model weights are separate artifacts: no weight was downloaded or bundled and a permissive code license alone does not clear each checkpoint's terms/provenance. Skipped on 6 GB target; conventional Lanczos resize is implemented instead. |
| Robust Video Matting | [PeterL1n/RobustVideoMatting](https://github.com/PeterL1n/RobustVideoMatting) | Repository is GPL-3.0 and last push shown in metadata was 2024. | PyTorch/TensorFlow/ONNX/CoreML paths have runtime-specific dependencies; mobile deployment needs conversion/runtime/NNAPI testing and temporal-state memory handling. Checkpoints are separate from source licensing; no model artifact license was established here. Skipped due GPL-3.0 compatibility implications, size/performance, and model clearance uncertainty. |
| LaMa | [advimman/lama](https://github.com/advimman/lama) | Active-ish research repository (last push shown: 2025); Apache-2.0 code. | PyTorch, large model/checkpoint and image-memory requirements; not a video matting model or a direct Android integration. Checkpoint/data licenses must be reviewed independently. Skipped as unrelated to the requested video background removal and too resource-heavy for a default mobile path. |

### License, binary and model safeguards

- FFmpeg's source license is build-dependent. Check the exact `ffmpeg -buildconf`, linked libraries, encoder/decoder configuration, binary supplier terms, and provide corresponding source/notices as required before redistributing any binary. H.264/H.265/other codec patent obligations are separate from copyright licenses.
- GStreamer is a framework with individually licensed plugins, not one uniform plugin license. Do not enable all plugins by default.
- Source-code license metadata does not establish a binary's provenance or the rights to model weights/training data. No third-party binary or checkpoint was added.
- GPL-3.0 Robust Video Matting and unknown WebRTC mirror licensing were not integrated; review repository-specific and artifact-specific terms before future use.

## Android and memory limits

This repo currently has no Android Gradle module, JNI layer, or Android UI. The Python engine is usable where Python and executable FFmpeg/FFprobe can run, but it does not by itself provide an Android APK. An Android host integration should use scoped/document-provider file access, app-private temporary outputs, per-ABI audited FFmpeg builds, bounded concurrency, cancellation, and resolution limits. Processing is streamed by FFmpeg rather than buffering entire video files in Python; image filters still allocate decoder/encoder frame buffers, so process one image/video job at a time on a 6 GB device. No AI model is downloaded or required.
