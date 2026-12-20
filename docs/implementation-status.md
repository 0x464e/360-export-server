# Implementation status

## Run from the checkout

- Backend dependencies and tests: `uv sync --locked` and `uv run pytest`.
- Static checks: `uv run ruff check` and `uv run pyright`.
- Web: `npm ci --prefix web && npm run build --prefix web`.
- Browser: `npx --prefix web playwright install chromium` then `npm test --prefix web`.
- Compose fixture: build the images with the [local build instructions](building.md), then run `uv run --locked python tests/compose_smoke.py` to check the slim controller. On a Linux NVIDIA host, run the same command with `--full --fixture /private/authorized-fixture.insp` to check a bundled SDK export and restart. The test host needs Docker, FFmpeg and temporary storage writable by container UID 1000.

## Packaged artifacts

The project is named `360-export-server`. The app code is MIT-licensed, and the packaged dependencies carry separate notices. Both Linux images and the portable Windows x64 ZIP were built locally. The artifact build commands are separate from release automation.

| Artifact | Verified behavior |
| --- | --- |
| Slim Debian Bookworm controller | Built without the SDK, models, bridge, or worker execution modules. The CLI exposes controller and diagnostics modes. The controller rejects local job targets, accepts authenticated external workers, validates incoming media, and preserves its publication across Compose restart. |
| Full Ubuntu 22.04 Linux x64 image | Compiled the bridge from source against the private Media SDK 3.2.0 and InsMetaDataSDK 2.0.2 inputs. The bundled bridge reports SDK 3.2.0. On WSL Linux with an RTX 5090, GPU-enabled Compose probed and published P6 with full decode and retained the publication across restart. The same image also ran in standalone worker mode and returned a synthetic flat MP4 to the slim controller. |
| Worker-only Windows x64 ZIP | Built the bridge with MSVC 14.52 and packaged the SDK 3.2.0, metadata SDK 2.0.2, models, embedded Python 3.14.4, locked worker dependencies and media tools. The worker ran on native Windows with an RTX 5090 from an extracted directory containing spaces and a PATH limited to Windows system directories. It saved Windows-protected enrollment, streamed P6 and V6 to the slim controller for validated publication, drained cleanly, and processed a synthetic flat import after restart with saved enrollment. |
| Standalone Windows x64 ZIP | Uses the same SDK and tools as the worker-only package. Adds the built web UI, SQL migrations and a launcher for a loopback controller with a built-in local worker. State lives under the current Windows profile so the ZIP can be replaced without reconfiguring. |

The packaged run passed 37 Linux Python tests and 10 targeted native Windows tests. The Linux suite skipped the Windows data-protection test and the opt-in source SDK test. Ruff, Pyright, the production web build and the Chromium workflow passed. The two Linux images were approximately 714 MB and 5.5 GB on disk. The Windows ZIP was approximately 1.11 GB.

## Slim controller on Linux ARM64

The existing `controller` target built for both platforms with the same Dockerfile and locks and without SDK build contexts. The Node, Ubuntu, uv and Debian images used by this target publish both platform variants. The build used the locked ARM64 Pydantic wheel and ARM64 frontend tool packages. Debian supplies native FFmpeg, FFprobe and Perl, with ExifTool packaged as an architecture-independent Perl program. Both images ran Python 3.12.13, FFmpeg and FFprobe 5.1.9, and ExifTool 12.57. [uv platform support](https://docs.astral.sh/uv/reference/policies/platforms/) · [Debian FFmpeg](https://packages.debian.org/bookworm/ffmpeg) · [Debian ExifTool](https://packages.debian.org/bookworm/libimage-exiftool-perl)

| Slim image | Docker size (uncompressed) | Compose smoke |
| --- | ---: | --- |
| `linux/amd64` | 713,570,252 bytes | Passed on x86_64 Linux |
| `linux/arm64` | 654,835,898 bytes | Passed under QEMU on x86_64 WSL Linux |

The smoke checked the web page and JavaScript, the ELF architecture of the native runtime files, and the absence of the SDK and local execution modules. The ARM64 filesystem inventory confirmed that the vendor runtime, bridge and models were absent. ExifTool in the ARM64 image independently read dimensions from a synthetic JPEG.

An enrolled amd64 host worker streamed a synthetic MP4 through each controller. Both controllers performed their own probe, full decode and digest checks, published matching bytes with a validated media record, and preserved the job and sole publication across Compose recreation. Ruff, Pyright, the production web build and the Chromium workflow passed. The source pytest suite passed 40 tests with four platform or opt-in skips.

The ARM64 result verifies emulated Linux userspace. A native ARM64 Compose run is the pre-release follow-up. The [build guide](building.md) records the local checks, future runner command and intended GHCR index.

## Linux image size audit

The full image is 5.497 GB uncompressed and its layer tars total about 2.278 GB with gzip level 6. The required Linux OpenCV binary accounts for 2.224 GB and contains 1.922 GB of CUDA kernels. The Windows worker ZIP unpacks to 2.744 GB with a different SDK library layout. See the [package measurements](image-size.md).

The full image now packages the actual 17-file model payload and excludes the separate camera-control library. Empty model directories and empty model files no longer qualify a worker to advertise AI or FlowState. The SDK runtime layer was reused in a cached rebuild with a different bridge binary. The controller-only target still builds independently of the SDK.

The Linux suite passed 40 tests with four platform or opt-in skips. Ruff, Pyright, the production web build, the slim-controller Compose smoke test and native Windows packaged diagnostics passed. The Windows check ran the updated model detection against the previously extracted SDK and tools.

On the native Debian Docker VM with an RTX 2070 SUPER, GPU-enabled Compose probed and published P6 and V6 with full decode and kept both publications through restart. Standalone traces from the bundled bridge showed model files opening during AI photo and video export. The SDK selected hardware encoding and decoding for X5 video in both AI and optical modes and for X6 10-bit video at 30000/1001 and 50/1. Independent frame counts matched the earlier native Linux outputs. An exploratory WSL RTX 5090 video trace stalled after a Vulkan driver error, so the video validation used the native Linux VM.

## CPU rendering feasibility

The Linux Media SDK 3.2.0 sample produced a valid full-resolution P6 optical photo and a reduced-resolution V5 H.264 video using Mesa llvmpipe with GPU devices inaccessible. It still required an EGL graphics context. Requesting AI for the same photo produced the optical result. CPU rendering stays outside initial release support. See the [compatibility matrix and test conditions](cpu-rendering.md).

## Standalone Windows verification

The standalone ZIP was built with MSVC 14.52, Media SDK 3.2.0 and InsMetaDataSDK 2.0.2, then launched on native Windows x64 with an RTX 5090. The unpacked path contained spaces and the process used a separate working directory and a system-only PATH. The launcher served the bundled web UI and JavaScript. Local and enrolled loopback workers both published byte-identical flat fixtures. A queued export for an already occupied path was refused and preserved the existing library file.

The native photo trial exposed an error in the controller's post-repair disk flush. The publisher now opens its writable staging copy with write access for that flush. The synthetic publication regression fails before the change and passes afterward on native Windows. The rebuilt ZIP published P6 to local NTFS with full decode and the expected panorama metadata. [Microsoft FlushFileBuffers documentation](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-flushfilebuffers)

The standalone app also finished V6 after drain was requested during rendering. Independent checks confirmed 7680×3840, 30000/1001 fps, 757 decoded frames, HEVC Main 10, stereo AAC, spherical metadata, capture time, and GPS. Restarting from a relocated extraction retained the catalog, administrator password, and existing publication. The staged inputs and pre-existing library file matched their original bytes after testing.

The follow-up passed 39 Linux Python tests with four platform or opt-in skips, 11 targeted native Windows tests, Ruff, Pyright, the production web build, Chromium, and the slim-controller Compose smoke test. An idle worker now waits briefly after an empty claim during controller shutdown.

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
- The earlier Bookworm image could not load the vendor libraries, including `libtiff.so.5`. The successful tests used Ubuntu 22.04 with a read-only SDK mount. The current full image bundles the tested SDK for Ubuntu 22.04.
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

- GitHub Actions artifact publishing and release distribution are separate from the verified local builds.
- High-frame-rate playback timing, PureVideo and other special modes need separate validation before expanding support.
- Live Immich scanning, multi-GiB transfers and network storage publication semantics need deployment testing. A dedicated read-only SMB identity and direct read-only bind mount for the controller still need a scoped TrueNAS deployment test.
- Split-lens, brackets and other ambiguous source groups remain review cases. Browser preview, visual seam scoring, per-GPU routing and encode checkpointing are beyond this implementation.
