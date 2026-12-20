# Build the deployment artifacts locally

These commands are for developers and artifact builders. Follow the [deployment guide](deployment.md) to use the finished artifacts.

## Release automation

Release Please manages the version, CHANGELOG and draft on `master`. Trusted hosted jobs build artifacts from the exact release commit. The [maintainer guide](releasing.md) covers GitHub settings, private SDK asset preparation, rehearsal, staging and publication.

## Linux images

Build the slim controller without an SDK from the checkout. The same Alpine 3.25 target builds for either Linux platform. It uses uv-managed musl Python 3.12 and requires wheels for all locked runtime packages. Alpine provides FFmpeg, FFprobe, ExifTool and the CA bundle. The full image uses its own glibc Python build stage. Both images reuse the architecture-independent frontend built with Node and npm.

```sh
docker buildx build --load --platform linux/amd64 --target controller \
  --tag 360-export-server:controller-amd64 .
docker buildx build --load --platform linux/arm64 --target controller \
  --tag 360-export-server:controller-arm64 .
```

Load the variant matching the Docker host. For the default Compose configuration, build with the same platform flag and `--tag 360-export-server:controller`, or set `EXPORT360_IMAGE` to the platform-specific tag. Building and running a non-native variant requires a builder and Docker host with emulation already available. [Docker multi-platform builds](https://docs.docker.com/build/building/multi-platform/)

For the full x64 image, extract the Media SDK 3.2.0 and the InsMetaDataSDK 2.0.2 into separate private directories. Use the Media SDK root containing `include/` and `MediaSDK-3.2.0-linux-amd64.deb` and the metadata SDK root containing `include/` and `lib/libInsMetaDataSDK.so`. The inputs are separate named build contexts and stay outside the ordinary source context. [Docker build contexts](https://docs.docker.com/build/concepts/context/)

```sh
docker buildx build --load --platform linux/amd64 --target full --tag 360-export-server:full \
  --build-context media_sdk=/private/linux-media-sdk \
  --build-context metadata_sdk=/private/linux-metadata-sdk .
```

The full build uses Ubuntu 22.04 and compiles the C++ bridge against the supplied Linux SDK headers and libraries. It packages the Media and metadata runtime libraries with the model payload from the Debian package's `bin/models`. It excludes the separate camera-control library and checks that the models directory contains a nonempty model file. The SDK runtime has its own image layer, so a cached rebuild can reuse that layer when the bridge changes. The bridge gets its own library search path so that FFmpeg and Python load their normal system libraries. The compiler, SDK development files, example programs, and archives stay outside the runtime image. The slim Alpine controller excludes the worker, executor, and SDK bridge client.

### Release Docker images

The release pipeline publishes the controller as a single Docker Hub tag with native `linux/amd64` and `linux/arm64` manifests. The full image is a separate `linux/amd64` target. Docker release tags use the application version and the `-controller` suffix for the slim image. The rolling tags are `latest` and `controller`.

### Alpine maintenance and corresponding source

Alpine 3.25 currently supports both repositories used by the controller. Check community security support when releasing and repeat native validation after upgrading the stable branch. Use `--pull --no-cache` to refresh base image and APK inputs for release preparation. [Alpine release branches](https://www.alpinelinux.org/releases/)

Release artifacts carry package inventories for their exact images. For local builds, retain the image digest, package database, repositories, and FFmpeg build configuration. Run these commands with the matching image on its target platform.

```sh
image=360-export-server:controller-amd64
docker run --rm --entrypoint cat "$image" /lib/apk/db/installed > alpine-packages-amd64.txt
docker run --rm --entrypoint cat "$image" /etc/apk/repositories > alpine-repositories-amd64.txt
docker run --rm --entrypoint ffmpeg "$image" -buildconf > ffmpeg-build-amd64.txt 2>&1
```

In the APK database, `P:`, `V:`, `A:` and `L:` identify the package, version, architecture and license. Use its origin (`o:`) and aports commit (`c:`) to retrieve the exact packaging recipe, patches and build scripts. Use the recipe's source list and checksums to collect and verify the matching upstream inputs. Do this for both manifests, including the base packages and the applicable linked libraries. Retain the component-specific notices and license texts. [Alpine aports](https://gitlab.alpinelinux.org/alpine/aports) · [FFmpeg license information](https://ffmpeg.org/legal.html)

The full Ubuntu image inventory records binary and source package names and exact versions. Retrieve matching Ubuntu source packages using `apt-get source SOURCE=VERSION` with the appropriate `deb-src` pockets enabled. Retain the original tarballs and Debian packaging or obtain the exact historical source from the Ubuntu archive when a version has been superseded. The Windows inventories record installed tools, dependencies and FFmpeg build flags. Collect the matching Windows FFmpeg and linked library sources and build scripts, the ExifTool and bundled Perl sources, and the applicable notices from the supplied distributions. Include Python and native wheel source and notices wherever their terms require them. Collect the release SDK notices and verify that the final runtime bundles satisfy the vendor's redistribution terms. [Ubuntu package sources](https://launchpad.net/ubuntu) · [FFmpeg licensing](https://ffmpeg.org/legal.html)

Before pushing binaries, arrange equivalent access to the corresponding source specified by the applicable licenses. Host versioned source and notices archives alongside the release and link them from the image's GHCR description or release documentation. Identify the matching platform digests and keep the sources available with the binaries. The image includes common license texts under `/app/licenses` and keeps the APK inventory. Source and component notices are release assets, including for mirrored upstream inputs whose URLs may change. The publish workflow requires their verified digests and a release review for the exact artifact receipts. [Third-party notices](../THIRD_PARTY_NOTICES.md) · [GNU GPL v3](https://www.gnu.org/licenses/gpl-3.0.html)

## Official SDK downloads

Request Media SDK 3.2.0 and InsMetaDataSDK 2.0.2 directly from Insta360 for each platform. In the combined Camera/Media SDK download, extract the Media SDK and InsMetaDataSDK inner archives into separate roots. Keep their directory structures and supplied notices. The Linux media root contains the Debian package beside `include/`. The Linux metadata root contains `include/` and `lib/libInsMetaDataSDK.so`. The Windows media root contains `include/`, `lib/MediaSDK.lib` and `bin/` with the SDK DLLs and `models/`. The Windows metadata root contains `include/`, `lib/InsMetaDataSDK.lib` and `bin/InsMetaDataSDK.dll`. The build commands use these directories directly. [Insta360 SDK downloads](https://onlinemanual.insta360.com/developer/en-us/resource/sdk)

## Portable Windows x64 ZIPs

Use an x64 Visual Studio developer PowerShell with Desktop development with C++, CMake, and uv. Supply private extractions of the Windows Media SDK 3.2.0 and InsMetaDataSDK 2.0.2. Also supply the official Windows x64 Python embeddable ZIP, the FFmpeg directory containing `ffmpeg.exe` and `ffprobe.exe`, and the Windows ExifTool directory with its companion files. Use redistributable tool builds and include their licenses, notices, and corresponding source information in the tool notices directory. [Python's embeddable distribution](https://docs.python.org/3/using/windows.html#the-embeddable-package) · [FFmpeg license information](https://ffmpeg.org/legal.html)

```powershell
.\deploy\build-windows-package.ps1 `
  -MediaSdk C:\private\media-sdk `
  -MetadataSdk C:\private\metadata-sdk `
  -PythonZip C:\private\python-embed-amd64.zip `
  -FfmpegDir C:\private\ffmpeg\bin `
  -ExifToolDir C:\private\exiftool `
  -ToolNotices C:\private\tool-notices `
  -OutputZip C:\private\360-export-worker-win-x64.zip
```

Both ZIPs are assembled by the same builder. It compiles the x64 Release bridge, stages the SDK DLLs and models alongside it, installs the locked Python packages, and checks the package before writing the ZIP. The bridge uses Microsoft's mutex compatibility definition for the SDK's bundled MSVC runtime. [Microsoft STL changelog](https://github.com/microsoft/STL/wiki/Changelog#vs-2022-1710)

Extract the result to a new directory and run `python\python.exe -m export_server.windows_worker --diagnostics` from that directory to check the packaged installation. Open **Start worker.cmd** for the worker itself.

For the standalone ZIP, also have Node.js and npm available on the build machine. Run the same command with `-Standalone` and an output path such as `C:\private\360-export-server-win-x64.zip`. The builder runs the locked web build and includes its static assets and the SQL migrations. Extract the result and run `python\python.exe -m export_server.windows_controller --diagnostics` to check the package, or open **Start 360-export-server.cmd** to start the app.

## Isolated verification

```sh
uv sync --locked
uv run --locked pytest
uv run --locked ruff check
uv run --locked pyright
npm ci --prefix web && npm run build --prefix web
uv run --locked python tests/compose_smoke.py --platform linux/amd64 --image 360-export-server:controller-amd64
uv run --locked python tests/compose_smoke.py --platform linux/arm64 --image 360-export-server:controller-arm64
uv run --locked python tests/compose_smoke.py --full --fixture /private/authorized-fixture.insp
```

The slim smoke uses an isolated source worker to stream and publish an H.264 fixture, then checks that the job and publication survive restart. It checks the ELF architecture of Python, Pydantic, FFmpeg, FFprobe and Perl when given a platform. It also checks the musl runtime, non-root identity, absence of the SDK and local execution modules, and runs HEVC/AAC and JPEG metadata repair and full decoding using bundled tools. For a native ARM64 pre-release run, use an ARM64 Linux host or the workflow's `ubuntu-24.04-arm` runner. [GitHub-hosted runner labels](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)

The full smoke uses the bundled SDK on a GPU host, copies the supplied fixture to scratch, and validates the produced media with full decode. The hosted release job uses `--full --no-gpu` for synthetic flat publication with a bridge load and model availability check.

The source-development entry point is `uv run --locked python -m export_server controller` after building the web app. Source tests and the synthetic smoke harness use host media tools. Packaged applications use their bundled tools. Public test fixtures are synthetic. Store SDK inputs, private test outputs, and built packages outside Git.
