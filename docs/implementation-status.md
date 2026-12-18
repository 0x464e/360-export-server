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

- All five bridge and published exports passed independent full decode. Video geometry, exact cadence, frame counts, color metadata, audio layout and both spherical markers matched the earlier vendor CLI exports. AAC packet hashes matched. The HEVC and JPEG coded streams differed, so visual comparison remains open.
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

## Remaining checkpoints

- Native Windows linking and rendering remain pending after a header syntax check on Linux.
- High-frame-rate playback timing, PureVideo and other special modes need separate validation before expanding support.
- Live Immich scanning, multi-GiB transfers, real UNC/SMB mappings and network storage publication semantics need deployment testing.
- Split-lens, brackets and other ambiguous source groups remain review cases. Browser preview, visual seam scoring, per-GPU routing and encode checkpointing are beyond this implementation.
