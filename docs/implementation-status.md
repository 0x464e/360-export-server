# Implementation status

See the [build guide](building.md) for assembling and testing the packages and the [deployment guide](deployment.md) for running them. The packages use Media SDK 3.2.0 and InsMetaDataSDK 2.0.2 where stitching is available.

## Package validation

| Artifact | Verified behavior |
| --- | --- |
| Slim Alpine controller, amd64 | On x86_64 WSL, Compose served the web UI, enrolled an external worker, fully decoded and published the streamed H.264 result, and preserved the job and publication across restart. Bundled tools also verified HEVC Main and Main 10 with AAC, spherical metadata, photo metadata repair, capture timestamps, GPS and full decode. |
| Slim Alpine controller, ARM64 | The same Compose and synthetic media checks passed under QEMU on x86_64 WSL with a native amd64 external worker. The package used ARM64 musl Python, a musllinux Pydantic wheel, and ARM64 FFmpeg, FFprobe and Perl. Native ARM64 validation is pending. |
| Full Linux x64 image | On native Linux with an RTX 2070 SUPER, GPU Compose probed and published X6 photo and 10-bit video with full decode and retained their publications across restart. Bundled bridge tests also covered X5 AI and optical video and X6 50 fps video with hardware encoding and decoding. A bundled X6 photo passed under WSL with an RTX 5090. The WSL video trial stalled after a Vulkan driver error. |
| Portable Windows x64 worker | On native Windows with an RTX 5090, the bundle ran from a directory containing spaces with a system-only PATH. It saved protected enrollment and streamed X6 JPEG and 10-bit HEVC results to a Linux controller for validated publication. Mixed deployment verified explicit worker assignment, cancellation, lease recovery after disconnection, and graceful drain. A scoped UNC trial read fixture copies and returned results over HTTP. |
| Standalone Windows x64 ZIP | The native RTX 5090 build served its packaged web UI, published local photo and video exports, and accepted a loopback worker. It preserved the catalog, administrator password and published output after the extracted application moved to a new directory. |

The slim package excludes the SDK, models, bridge and local worker execution modules. Both controller images used Alpine 3.23.8, uv-managed CPython 3.12.13, FFmpeg 8.0.1 and ExifTool 13.68. The Ubuntu 22.04 full image rebuilt and passed its X6 photo smoke again on WSL with an RTX 5090.

An amd64 Bookworm controller published a fixture, then stopped and restarted with the Alpine image using the same state volume. The existing settings, job and published file survived the switch.

The retained 8K X5 HEVC Main video, 8K X6 HEVC Main 10 video, and full-size X6 JPEG matched the Bookworm checks and fully decoded on Alpine amd64. The checks compared geometry, frame count, rational cadence, color, audio, spherical metadata, and capture time and GPS where present. The emulated ARM64 image fully decoded the X5 video and X6 JPEG. It matched the X6 video metadata and decoded samples from three positions, and its full X6 video decode reached the 600-second experiment limit. A synthetic Main 10 clip fully decoded on both architectures.

| Slim controller | Bookworm uncompressed / compressed | Alpine uncompressed / compressed | FFmpeg and added dependencies installed / compressed |
| --- | ---: | ---: | ---: |
| Linux amd64 | 713.57 / 251.41 MB | 296.14 / 101.32 MB | 132.57 / 49.45 MB |
| Linux ARM64 | 654.84 / 228.41 MB | 274.37 / 97.48 MB | 107.79 / 45.31 MB |

Uncompressed images use Docker's reported size. Compressed figures sum individually gzipped layer tars at level 6. FFmpeg installed size sums the package database sizes of additions to an otherwise identical Alpine package layer with CA certificates and ExifTool. Its compressed contribution is the difference between the two package layers.

The full image is 5.497 GB uncompressed and approximately 2.278 GB compressed. The required Linux OpenCV binary accounts for 2.224 GB, including 1.922 GB of CUDA kernels. The full Linux image keeps the vendor libraries and models in a reusable layer separate from the bridge. Both Windows ZIPs are approximately 1.11 GB and use a different runtime layout.

## Workflow verification

- Synthetic tests cover queue leases and recovery, transfer retries and digest rejection, storage outages, no-clobber publication, and protection for manually managed outputs. Browser coverage includes setup, selection, worker assignment, queue controls, and review.
- GPU validation covered exact rational cadence and frame counts, HEVC Main and Main 10, color metadata, audio, full decode, panorama tagging, capture time, and eligible GPS. Reviewed modes include Bullet Time, PureVideo, timelapse, ordinary 59.94/119.88 fps and ambiguous source groups.
- GPU-free feasibility tests used Media SDK 3.2.0 with headless Mesa llvmpipe. Full-resolution optical photo and reduced-resolution H.264 video succeeded. An AI request produced the optical photo result, and both reduced HEVC trials timed out. The SDK required a working graphics context. CPU rendering is outside initial release support.

## Playback observations

The owner verified Immich playback in desktop and phone browsers, including full-quality playback, GPS and known timezones. AI stitching looked better than optical flow in the tested footage. Insta360 Studio's JPEG showed the same subtle washed-out colors as the application's JPEG. A tested Studio match-source video was about twice the size of the SDK-default export with no obvious visual gain. P5 is an accidental black photograph and serves only as a technical fixture. Export defaults remain based on these practical tests.

## Release readiness

The release controller uses Alpine 3.25. Both variants passed its local Compose and media suite on x86_64 WSL, with QEMU for ARM64. The Bookworm comparison above records the earlier Alpine 3.23 measurements. The release tooling now verifies SDK build inputs separately from the runtime outputs. Both SDK versions are hosted in the authorized private repository, with checksums pinned in the application manifest.

The workflow can validate feature and release PRs, stage artifacts for the exact release commit, and publish reviewed drafts. The release remains pending. In addition to hosted rehearsal, the first public release requires GPU verification of the draft artifacts on native Linux and Windows, and version-specific corresponding sources and notices. [Release procedure](releasing.md)

Live Immich notifications, large transfers and production network filesystem integration remain deployment checks. The UNC fixture trial used the existing desktop identity and a local controller mirror. A dedicated read-only SMB identity and a direct controller input mount remain unverified.

Private development notes index detailed validation logs, measurements and fixture evidence.
