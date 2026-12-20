# Implementation status

See the [build guide](building.md) for assembling and testing the packages and the [deployment guide](deployment.md) for running them. The packages use Media SDK 3.2.0 and InsMetaDataSDK 2.0.2 where stitching is available.

## Package validation

| Artifact | Verified behavior |
| --- | --- |
| Slim Linux controller, amd64 | The Compose smoke test served the web UI, enrolled an external worker, independently verified and published the streamed result, and preserved the publication across restart. |
| Slim Linux controller, ARM64 | The same smoke passed on x86_64 WSL under QEMU with a native amd64 external worker. The package contained ARM64 Python, Pydantic, FFmpeg, FFprobe, and Perl. ExifTool read a synthetic JPEG. The test exercised flat publication. Spherical metadata repair and a native ARM64 smoke run remain open. |
| Full Linux x64 image | On native Linux with an RTX 2070 SUPER, GPU Compose probed and published X6 photo and 10-bit video with full decode and retained their publications across restart. Bundled bridge tests also covered X5 AI and optical video and X6 50 fps video with hardware encoding and decoding. A bundled X6 photo passed under WSL with an RTX 5090. The WSL video trial stalled after a Vulkan driver error. |
| Portable Windows x64 worker | On native Windows with an RTX 5090, the bundle ran from a directory containing spaces with a system-only PATH. It saved protected enrollment and streamed X6 JPEG and 10-bit HEVC results to a Linux controller for validated publication. Mixed deployment verified explicit worker assignment, cancellation, lease recovery after disconnection, and graceful drain. A scoped UNC trial read fixture copies and returned results over HTTP. |
| Standalone Windows x64 ZIP | The native RTX 5090 build served its packaged web UI, published local photo and video exports, and accepted a loopback worker. It preserved the catalog, administrator password and published output after the extracted application moved to a new directory. |

The slim package excludes the SDK, models, bridge and local worker execution modules. The recorded Docker sizes are 714 MB for the amd64 slim image, 655 MB for ARM64 and 5.497 GB for the full image. The full image's layer tars compress to approximately 2.278 GB with gzip level 6. The required Linux OpenCV binary accounts for 2.224 GB, including 1.922 GB of CUDA kernels. Both Windows ZIPs are approximately 1.11 GB. Their runtime uses a different library layout. The full Linux image keeps the vendor libraries and models in a reusable layer separate from the bridge.

## Workflow verification

- Synthetic tests cover queue leases and recovery, transfer retries and digest rejection, storage outages, no-clobber publication, and protection for manually managed outputs. Browser coverage includes setup, selection, worker assignment, queue controls, and review.
- GPU validation covered exact rational cadence and frame counts, HEVC Main and Main 10, color metadata, audio, full decode, panorama tagging, capture time, and eligible GPS. Reviewed modes include Bullet Time, PureVideo, timelapse, ordinary 59.94/119.88 fps and ambiguous source groups.
- GPU-free feasibility tests used Media SDK 3.2.0 with headless Mesa llvmpipe. Full-resolution optical photo and reduced-resolution H.264 video succeeded. An AI request produced the optical photo result, and both reduced HEVC trials timed out. The SDK required a working graphics context. CPU rendering is outside initial release support.

## Playback observations

The owner verified Immich playback in desktop and phone browsers, including full-quality playback, GPS and known timezones. AI stitching looked better than optical flow in the tested footage. Insta360 Studio's JPEG showed the same subtle washed-out colors as the application's JPEG. A tested Studio match-source video was about twice the size of the SDK-default export with no obvious visual gain. P5 is an accidental black photograph and serves only as a technical fixture. Export defaults remain based on these practical tests.

## Remaining release checks

- Run the slim controller smoke on native ARM64 before publishing its multi-platform image.
- Finish GitHub release packaging and publishing. The [build guide](building.md) records the artifact commands and intended GHCR manifest.
- Verify live Immich scan integration, large transfers, and network filesystems in deployment. The UNC fixture trial used the existing desktop identity and a local controller mirror. A dedicated read-only SMB identity and a direct controller input mount remain unverified.

Private development notes index detailed validation logs, measurements and fixture evidence.
