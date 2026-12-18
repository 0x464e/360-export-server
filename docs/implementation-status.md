# Implementation status

## Run from the checkout

- Backend dependencies and tests: `uv sync --locked` and `uv run pytest`.
- Static checks: `uv run ruff check` and `uv run pyright`.
- Web: `npm ci --prefix web && npm run build --prefix web`.
- Browser: `npx --prefix web playwright install chromium` then `npm test --prefix web`.
- Compose fixture: `uv run python tests/compose_smoke.py` on a Linux host with local Docker, FFmpeg and writable temporary storage for container UID 1000. Add `--sdk-runtime /path/to/private-runtime` on a GPU host to check the Compose worker can load the SDK.

## Evidence

Local verification completed on Linux: 36 Python tests passed, with the opt-in real-media SDK test skipped. Ruff, Pyright, the production web build and the Chromium workflow passed. The local Compose fixture built, imported, stopped the server through its drain control, recreated the container and verified the existing export with no duplicate.

- Synthetic flat MP4 imports exercise read-only source access, byte and media validation, no-clobber publication, history, rescan, and restart.
- Real controller and worker processes on loopback exercise local-plus-remote pinning and remote-only mode without an SDK. Tested shared input and result, streamed input and result, and shared input with streamed result.
- Synthetic recovery tests exercise concurrent claims, leases and stale completions, duplicate completion, replayed transfer chunks, digest mismatch, disk failure, mount loss and a crash between linking and committing.
- Browser tests cover setup, scanning, folder navigation, worker enrollment, offline pinning, retargeting, history, queue drain controls, manual review and settings.
- Synthetic SDK fixtures cover the photo job and GPano/EXIF repair, independent HEVC/AAC validation and lossless metadata repair. A failed SDK parse is recorded in Review even if an independent probe also rejects the file.
- Synthetic tests cover manual upload and adopt, protected outputs, confirmed removal, capture time, GPS states, scheduling baseline, retryable Immich scan requests and redacted batch webhooks.

## Real Linux SDK validation

The C++17 bridge was built with GCC 11 against Media SDK 3.2.0 and InsMetaDataSDK 2.0.2. The tests used isolated Ubuntu 22.04 containers on a Debian Linux host with an RTX 2070 SUPER. The standalone bridge and the local worker in GPU-enabled Compose both exported the five staged fixtures with AI stitching, FlowState, fusion and the SDK default bitrate. VRAM is the sampled whole-device peak during sequential, gated trials.

| Fixture | Output | Decoded video frames | Standalone render wall time | Peak device VRAM |
| --- | --- | ---: | ---: | ---: |
| X5 ordinary video | 7680×3840, 30000/1001, HEVC Main | 232 | 12.6 s | 4279 MiB |
| X6 ordinary video | 7680×3840, 30000/1001, HEVC Main 10 | 757 | 55.3 s | 6551 MiB |
| X6 ordinary 50 fps video | 7680×3840, 50/1, HEVC Main 10 | 1149 | 88.9 s | 6551 MiB |
| X5 photo | 11904×5952, JPEG | — | 1.9 s | 2075 MiB |
| X6 photo | 15520×7760, JPEG | — | 3.1 s | 2739 MiB |

- All five bridge and published exports passed independent full decode. Video geometry, exact cadence, frame counts, color metadata, audio layout and both spherical markers matched the earlier vendor CLI exports. AAC packet hashes matched. The HEVC and JPEG coded streams differed.
- Real video callbacks reached 100%. The invalid render produced a failed completion with no output. The app retained only the five validated publications, verified capture time, GPS and panorama metadata, and preserved encoded media through publication. Both photos were rerun after fixing preservation of their original EXIF manufacturer.
- Real Bullet Time, PureVideo, ordinary 119.88/59.94 fps, and timelapse controls remained in Review and were refused for stitching.
- The unmodified Bookworm image could not load the mounted vendor libraries, including `libtiff.so.5`. The GPU override selects Ubuntu 22.04. The default CPU/remote-only image remains Bookworm. The vendor bundle stays a read-only mount outside the build context.
- A healthy rescan and Compose recreation preserved the five exports and their catalog state without duplicate publications. Private evidence and retained exports are referenced by the optional local development notes.

## Manual playback and quality observations

The project owner tested the application's exports in Immich on desktop and phone browsers. Full-quality playback matched local playback, and GPS and known timezones displayed correctly in the tested files. Live Immich scanning remains a separate integration check.

- AI stitching looked better than optical flow on the footage compared.
- An Insta360 Studio JPEG showed the same subtle washed-out colors as the application's JPEG.
- A Studio match-source video was approximately twice the size of the SDK-default export, without an obvious visual improvement in that comparison.
- P5 was an accidental black photograph. Its export remains a technical decode and metadata fixture and is excluded from visual quality comparisons.

These are qualitative observations from the owner. Export defaults and configurable quality settings remain unchanged. Further bitrate and color calibration is deferred.

## Native Windows and mixed deployment validation

The x64 C++17 bridge was built with MSVC 14.52 against Windows Media SDK 3.2.0 and InsMetaDataSDK 2.0.2. A native Windows x64 Python 3.14 worker rendered on an RTX 5090 and returned results to an isolated Linux GPU Compose controller on the Docker VM. The controller's local worker was online and published a synthetic flat MP4 while the Windows worker was enrolled. Explicitly pinned panorama jobs ran on Windows. The bridge and jobs used AI stitching, FlowState, fusion and the SDK default bitrate, with full-decode validation enabled on the controller.

| Fixture | Independent Windows and Linux output checks | Standalone Windows render | Windows device VRAM at start / sampled peak |
| --- | --- | ---: | ---: |
| X6 ordinary video (V6) | 7680×3840, 30000/1001, 757 decoded frames, 25.258567 s, HEVC Main 10, limited-range BT.709, stereo AAC at 48 kHz | 40.4 s | 11676 / 17171 MiB |
| X6 photo (P6) | 15520×7760, 8-bit baseline JPEG, full decode, GPano dimensions and original EXIF capture time | 22.0 s | 11879 / 14042 MiB |

- Windows process-level GPU counters recorded video decode, video encode, 3D and copy activity for V6, and 3D and copy activity for P6. The whole-device VRAM samples include other desktop activity. V6 progress advanced to completion and the standalone export matched the equivalent Windows vendor CLI export byte for byte.
- Independent FFprobe, FFmpeg and ExifTool checks confirmed the video spherical markers, capture time, GPS and audio/video timing. The photo retained its original camera tags and capture time. HEVC, AAC and JPEG packet or codestream hashes differed between platforms. In each Windows fixture, the standalone and published coded stream hashes matched. The application published only after validation and metadata repair.
- The Windows worker enrolled over an isolated SSH forward and reported SDK `3.2.0`, X5/X6, 8/10-bit support and AI, optical and FlowState capabilities. It probed and published V6 and P6 with both directions streamed through the controller. An isolated TrueNAS fixture share also served real UNC reads with HTTP result return. The controller used a local mirror of the fixture copies because the Docker daemon could not traverse the existing NAS mount. The desktop identity could open a scratch copy for writing, so dedicated read-only SMB identity and direct controller mounting remain follow-up checks.
- An administrator cancellation fenced an in-progress V6 attempt and left no output. Disconnecting only the Windows worker's transport expired the V6 lease, and the same pinned job ran again on Windows and published once after reconnect. Ctrl+C during a native P6 assignment let the launcher return the result and exit successfully.
- The initial MSVC build raised `0xC0000005` when starting V6. A synthetic mutex program reproduced the crash when it loaded the vendor's app-local MSVC runtime. The bridge build now selects compatible mutex initialization on MSVC. The corrected build passed the native V6 render. [Microsoft STL changelog](https://github.com/microsoft/STL/wiki/Changelog#vs-2022-1710)
- Native Windows passed nine targeted synthetic tests and the opt-in V6 full-decode smoke test. Two POSIX fixture tests were skipped on Windows. The full Linux Python suite passed with 36 tests and one opt-in skip. Ruff, Pyright and the production web build passed.

## Remaining checkpoints

- High-frame-rate playback timing, PureVideo and other special modes need separate validation before expanding support.
- Live Immich scanning, multi-GiB transfers and network storage publication semantics need deployment testing. A dedicated read-only SMB identity and direct read-only bind mount for the controller still need a scoped TrueNAS deployment test.
- Split-lens, brackets and other ambiguous source groups remain review cases. Browser preview, visual seam scoring, per-GPU routing and encode checkpointing are beyond this implementation.
