# CPU rendering feasibility

The Insta360 guide lists a discrete GPU as a Media SDK 3.x requirement. The API reference separately documents software video codecs, CUDA detection control, and CPU image processing. The supplied 3.2.0 headers, example and `MediaSDKTest -help` agree on these controls. The image example sets CUDA and image processing options. The video example also passes the software codec options. [Desktop SDK guide](https://github.com/Insta360Develop/Insta360-Developer_Docs/blob/main/docs/en/sdk/x-ace-go/desktop/guide.md) · [Media SDK API reference](https://insta360develop.github.io/Insta360-Developer_Docs/en/x/desktop/media/)

## What the controls do

| Sample flag | SDK setting | Observed effect |
| --- | --- | --- |
| `-disable_cuda` | `EnableCuda(false)` | Stitching still initialized EGL and OpenGL. |
| `-enable_soft_encode -enable_soft_decode` | `SetSoftwareCodecUsage(true, true)` | The video sample reported software codec selection. |
| `-image_processing_accel cpu` | `SetImageProcessingAccelType(ImageProcessingAccel::kCPU)` | With CPU processing requested, optical flow logged CPU blending and FlowState logged CPU computation. |
| `-stitch_type aistitch` | `SetStitchType(STITCH_TYPE::AIFLOW)` | The GPU-free P6 trial logged DISFLOW and AIFLOW version 0. Its JPEG was byte-identical to the matching optical flow trial. |

## Test conditions

The offline vendor binary and the privately staged SDK runtime ran in Ubuntu 22.04 containers on the native Debian Docker VM. The VM exposes 12 vCPUs on a Ryzen 7 3700X. Trials ran one at a time with a three-CPU quota, 6 GiB of RAM, no swap, per-run deadlines and read-only input/SDK mounts. The GPU-free runs used explicit `runc`, no GPU device requests, no mapped devices, no network and no NVIDIA injection. The containers verified that GPU device paths and the host CUDA, NVENC and NVDEC driver libraries were absent. They still had the SDK's shipped CUDA user-space libraries.

The base image already supplied Mesa llvmpipe over headless EGL. A second isolated image added tracing tools and Mesa software Vulkan for diagnosis. Its photo traces opened `swrast_dri.so` and logged llvmpipe as the GL renderer with Vulkan disabled for blending. The experiments did not need an X server. Masking the Mesa rasterizer produced an EGL initialization failure and no JPEG, even though the vendor executable exited zero. With the RTX 2070 SUPER exposed, the same software-flagged photo used NVIDIA OpenGL. The controls select individual parts of the pipeline and leave the graphics context requirement in place.

The common command used `MediaSDKTest -inputs <fixture> -output <result> -model_root_dir /sdk/bin/models/ -output_size <width>x<height> -stitch_type optflow -disable_cuda -enable_soft_encode -enable_soft_decode -image_processing_accel cpu --log_level info`. Individual tests changed the resolution, codec and stabilization/fusion options shown below.

## Compatibility matrix

| Trial | Outcome | Wall time | Peak RAM | Average CPU |
| --- | --- | ---: | ---: | ---: |
| P6 optical, 1920×960, GPU-free | Valid JPEG with llvmpipe | 2.77 s | 1.92 GiB | 155% |
| P6 optical, 1920×960, GPU visible and CPU flags set | Valid JPEG with NVIDIA OpenGL | 3.47 s | 1.95 GiB | 132% |
| P6 optical, 1920×960, GPU-free with Mesa rasterizer masked | EGL failed and no JPEG was produced, exit 0 | 0.41 s | 0.03 GiB | 51% |
| P6 optical, 15520×7760, GPU-free with FlowState and fusion | Valid JPEG and CPU FlowState | 9.83 s | 3.08 GiB | 202% |
| P6 requested AI, 15520×7760, GPU-free with FlowState and fusion | Valid JPEG from the same observed optical path | 10.17 s | 3.10 GiB | 201% |
| V5 optical, 1920×960, GPU-free H.264, first trial | Deadline at 55% progress | 100.11 s | 2.01 GiB | 299% |
| V5 optical, 1920×960, GPU-free HEVC | x265 and software decode selected. Deadline at 98%, no finalized MP4 | 240.09 s | 2.23 GiB | 298% |
| V5 optical, 1920×960, GPU-free H.264, longer trial | Valid 232-frame panorama with AAC | 176.32 s | 2.07 GiB | 299% |
| V6 optical, 1920×960, GPU-free HEVC Main 10 with FlowState and fusion | Software Main 10 initialized. Deadline at 10%, no finalized MP4 | 90.12 s | 2.87 GiB | 295% |

Peak RAM is the container cgroup high-water mark including file cache. A CPU reading of 100% is one logical CPU. The full-resolution photo and GPU-visible control timings include syscall tracing. The earlier untraced GPU bridge photo took 3.1 seconds with AI, FlowState and fusion. The different algorithm and tracing prevent a controlled speed comparison.

Independent FFprobe and FFmpeg checks confirmed the full-resolution photo as a baseline 15520×7760 JPEG with full-range `yuvj420p` and successful full decode. The raw sample JPEG needs the application's usual GPano metadata repair. The reduced CPU and GPU-visible images looked alike with FlowState off. The full-resolution CPU image with FlowState on was visually consistent with the earlier GPU panorama at preview scale. The full-resolution optical and requested-AI photo traces opened no `.ins` model files. The SDK reported CPU FlowState initialization in both. The matching JPEG hashes and DISFLOW logs are the basis for treating the requested-AI trial as optical output.

The V5 HEVC trial continued after a missing `libcuda.so.1` diagnostic. The V6 trial logged software HEVC decoding, x265 Main 10, `yuv420p10le`, and CPU FlowState. FFprobe rejected both partial files for a missing `moov` atom after the deadlines. These were timeouts without a cgroup OOM. Full-resolution video and G1 were omitted after the reduced HEVC results exhausted their budgets.

The longer H.264 trial had FlowState and fusion off. Independent full decode yielded 232 frames at exactly 30000/1001 fps, 7.741067 s, H.264 Constrained Baseline, 8-bit full-range BT.709 and equirectangular metadata. The 48 kHz stereo AAC stream lasted 7.722667 s and its encoded packet hash matched the earlier GPU export. Private frame previews confirmed coherent stitches and the expected pose variation with stabilization off. The earlier untraced GPU export completed in 12.6 s at 7680×3840, with HEVC, AI, FlowState and fusion. The different settings make these practical wall times for the tested configurations.

## Release recommendation

Keep the initial release on the GPU rendering path. Software EGL makes GPU-free optical photo export feasible on this host. The video timing, unverified HEVC result, and observed substitution for requested AI make CPU rendering unsuitable for the current general-purpose worker. The slim controller already supports GPU-free operation with external rendering workers.

If there is demand for a later experimental CPU photo worker, use the existing full image and worker process with an explicit backend setting. Check that the selected EGL renderer works before advertising the backend. Apply the CUDA and CPU image-processing settings in the existing bridge. Report the backend alongside the existing capability fields and advertise only verified actions, cameras, stitch modes, and stabilization. For this evidence that would start with X6 optical photo export. Exclude AI from CPU capabilities and refuse an AI request routed to that backend. Enable CPU video only after software HEVC, bit depth, validation and resource limits pass on the corresponding export profiles.
