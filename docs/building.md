# Build the deployment artifacts locally

These commands are for developers and artifact builders. Follow the [deployment guide](deployment.md) to use the finished artifacts.

## Linux images

Build the slim controller without an SDK from the checkout.

```sh
docker buildx build --load --target controller --tag 360-export-server:controller .
```

For the full x64 image, extract the Media SDK 3.2.0 and the InsMetaDataSDK 2.0.2 into separate private directories. Use the Media SDK root containing `include/` and `MediaSDK-3.2.0-linux-amd64.deb` and the metadata SDK root containing `include/` and `lib/libInsMetaDataSDK.so`. The inputs are separate named build contexts and stay outside the ordinary source context. [Docker build contexts](https://docs.docker.com/build/concepts/context/)

```sh
docker buildx build --load --platform linux/amd64 --target full --tag 360-export-server:full \
  --build-context media_sdk=/private/linux-media-sdk \
  --build-context metadata_sdk=/private/linux-metadata-sdk .
```

The full build uses Ubuntu 22.04 and compiles the C++ bridge against the supplied Linux SDK headers and libraries. It packages the Media and metadata runtime libraries with the model payload from the Debian package's `bin/models`. It excludes the separate camera-control library and checks that the models directory contains a nonempty model file. The SDK runtime has its own image layer, so a cached rebuild can reuse that layer when the bridge changes. The bridge gets its own library search path so that FFmpeg and Python load their normal system libraries. The compiler, SDK development files, example programs, and archives stay outside the runtime image. The lightweight Debian controller also excludes the worker, executor, and SDK bridge client.

## Portable Windows x64 ZIPs

Use an x64 Visual Studio developer PowerShell with Desktop development with C++, CMake, and uv. Supply private extractions of the Windows Media SDK 3.2.0 and InsMetaDataSDK 2.0.2. Also supply the official Windows x64 Python embeddable ZIP, the FFmpeg directory containing `ffmpeg.exe` and `ffprobe.exe`, and the Windows ExifTool directory with its companion files. Use redistributable tool builds and include their licenses, notices, and corresponding source information in the tool notices directory. [Python's embeddable distribution](https://docs.python.org/3/using/windows.html#the-embeddable-package) · [FFmpeg license information](https://ffmpeg.org/legal.html)

```powershell
.\deploy\build-windows-worker.ps1 `
  -MediaSdk C:\private\media-sdk `
  -MetadataSdk C:\private\metadata-sdk `
  -PythonZip C:\private\python-embed-amd64.zip `
  -FfmpegDir C:\private\ffmpeg\bin `
  -ExifToolDir C:\private\exiftool `
  -ToolNotices C:\private\tool-notices `
  -OutputZip C:\private\360-export-worker-win-x64.zip
```

The build compiles a fresh x64 Release bridge, stages it alongside the SDK's DLLs and models, installs the locked Python packages, and checks the packaged bridge and media tools before writing the ZIP. The bridge uses Microsoft's mutex compatibility definition for the SDK's bundled MSVC runtime. [Microsoft STL changelog](https://github.com/microsoft/STL/wiki/Changelog#vs-2022-1710)

Extract the result to a new directory and run `python\python.exe -m export_server.windows_worker --diagnostics` from that directory to check the packaged installation. Open **Start worker.cmd** for the worker itself.

For the standalone ZIP, also have Node.js and npm available on the build machine. Run the same command with `-Standalone` and an output path such as `C:\private\360-export-server-win-x64.zip`. The builder runs the locked web build and includes its static assets and the SQL migrations. Extract the result and run `python\python.exe -m export_server.windows_controller --diagnostics` to check the package, or open **Start 360-export-server.cmd** to start the app.

## Isolated verification

```sh
uv sync --locked
uv run --locked pytest
uv run --locked ruff check
uv run --locked pyright
npm ci --prefix web && npm run build --prefix web
uv run --locked python tests/compose_smoke.py
uv run --locked python tests/compose_smoke.py --full --fixture /private/authorized-fixture.insp
```

The first Compose smoke command uses the slim image and an isolated source worker to check remote publication and restart. The full command uses the bundled SDK on a GPU host, copies the supplied fixture to scratch, and validates the produced media with full decode. Skip `--fixture` for a synthetic flat import that still checks SDK and models detection.

The source-development entry point is `uv run --locked python -m export_server controller` after building the web app. Only the source-development environment needs host media tools. Public test fixtures are synthetic. Store SDK inputs, private test outputs, and built packages outside Git.
