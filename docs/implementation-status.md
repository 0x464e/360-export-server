# Implementation status

## Run from the checkout

- Backend dependencies and tests: `uv sync --locked` and `uv run pytest`.
- Static checks: `uv run ruff check` and `uv run pyright`.
- Web: `npm ci --prefix web && npm run build --prefix web`.
- Browser: `npx --prefix web playwright install chromium` then `npm test --prefix web`.
- Compose fixture: `uv run python tests/compose_smoke.py` on a Linux host with local Docker, FFmpeg and writable temporary storage for container UID 1000.

## Evidence

Local verification completed on Linux: 34 Python tests passed, with the opt-in real-media SDK test skipped. Ruff, Pyright, the production web build and the Chromium workflow passed. The local Compose fixture built, imported, stopped the server through its drain control, recreated the container and verified the existing export with no duplicate.

- Synthetic flat MP4 imports exercise read-only source access, byte and media validation, no-clobber publication, history, rescan, and restart.
- Real controller and worker processes on loopback exercise local-plus-remote pinning and remote-only mode without an SDK. Tested shared input and result, streamed input and result, and shared input with streamed result.
- Synthetic recovery tests exercise concurrent claims, leases and stale completions, duplicate completion, replayed transfer chunks, digest mismatch, disk failure, mount loss and a crash between linking and committing.
- Browser tests cover setup, scanning, folder navigation, worker enrollment, offline pinning, retargeting, history, queue drain controls, manual review and settings.
- The C++17 bridge built and linked with the supplied Media SDK 3.2.0 and InsMetaDataSDK 2.0.2 in an isolated Ubuntu 22.04 container. Version negotiation and structured rejection of a generated invalid INSV were exercised. The Windows headers passed a GCC syntax check on Linux. A test-only adapter exercises the photo job and GPano/EXIF repair. A generated spherical HEVC/AAC fixture verifies independent video validation and lossless metadata repair. The application build context contains no proprietary runtime.
- Synthetic tests cover manual upload and adopt, protected outputs, confirmed removal, capture time, GPS states, scheduling baseline, retryable Immich scan requests and redacted batch webhooks.

## Hardware and deployment checkpoints

- The bridge still needs a real isolated end-to-end render on native Linux and linking plus rendering on Windows. Prior Linux vendor CLI measurements are reference evidence for conservative profile selection. Run `tests/test_sdk.py::test_opt_in_real_sdk_smoke` with explicitly supplied fixture and runtime paths when available.
- Independently verify high-frame-rate timing, PureVideo, special modes, bitrate overrides, image orientation, stabilization and player behavior before broadening eligibility. Live Immich scanning and playback, multi-GiB transfers, real UNC/SMB mappings and network storage publication semantics need deployment testing.
- Split-lens, brackets and other ambiguous source groups remain review cases. Browser preview, visual seam scoring, per-GPU routing and encode checkpointing are beyond this implementation.
