# Implementation status

## Run from the checkout

- Backend dependencies and tests: `uv sync --locked` and `uv run pytest`.
- Static checks: `uv run ruff check` and `uv run pyright`.
- Web: `npm ci --prefix web && npm run build --prefix web`.
- Browser: `npx --prefix web playwright install chromium` then `npm test --prefix web`.
- Compose fixture: `uv run python tests/compose_smoke.py` on a Linux host with local Docker, FFmpeg and writable temporary storage for container UID 1000.

## Evidence

- Synthetic flat MP4 imports exercise read-only source access, byte and media validation, no-clobber publication, history, rescan, and restart.
- Real controller and worker processes on loopback exercise local-plus-remote pinning and remote-only mode without an SDK. Tested shared input and result, streamed input and result, and shared input with streamed result.
- Synthetic recovery tests exercise concurrent claims, leases and stale completions, duplicate completion, replayed transfer chunks, digest mismatch, disk failure, mount loss and a crash between linking and committing.
- Browser tests cover setup, scanning, folder navigation, worker enrollment, offline pinning, retargeting, history, queue drain controls, manual review and settings.
- The C++17 bridge was syntax-checked against the supplied Linux and Windows Media SDK 3.2.0 and InsMetaDataSDK 2.0.2 headers with GCC on Linux. A test-only adapter exercises the photo probe, render, validation, GPano/EXIF repair and publication path with generated images. The controller and the released build context include no proprietary runtime.
- Synthetic tests cover manual upload and adopt, protected outputs, confirmed removal, capture time, GPS states and retryable Immich scan API calls.

## Hardware and deployment checkpoints

- The bridge still needs native linking and a real isolated end-to-end render on Linux and Windows. Prior Linux vendor CLI measurements are reference evidence for conservative profile selection. Run `tests/test_sdk.py::test_opt_in_real_sdk_smoke` with explicitly supplied fixture and runtime paths when available.
- Independently verify high-frame-rate timing, PureVideo, special modes, bitrate overrides, image orientation, stabilization and player behavior before broadening eligibility. Live Immich scanning and playback, UNC/SMB mappings and network storage publication semantics need deployment testing.
- Split-lens, brackets and other ambiguous source groups remain review cases. Browser preview, visual seam scoring, per-GPU routing and encode checkpointing are beyond this implementation.
