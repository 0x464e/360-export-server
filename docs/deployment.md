# Deployment

## Compose controller

Use one controller instance and put its writable `/state` volume on local storage. SQLite WAL requires processes on the same host and does not support a network filesystem. Back up the entire state directory with the controller stopped, or use SQLite's backup API. [SQLite write-ahead logging](https://sqlite.org/wal.html)

Point `STITCH_INPUT_DIR` at a mounted recordings directory and `STITCH_LIBRARY_PARENT` at a directory with two existing children, `library` and `staging`. Grant container UID 1000 read access to recordings and write access to the destination children. Compose mounts the recordings read-only. Expose only `library` to an Immich external library. Keep `staging` outside its scan paths and on the same filesystem as `library`.

The application uses hard links for no-clobber publication. Try the isolated Compose smoke test or an isolated fixture on your target filesystem before using a library with real exports. Filesystems that reject hard links cannot publish through this path.

Keep the default on-demand Compose setup to start and stop imports as needed. For a remote-only controller, set the following values in a local environment file or shell before starting Compose.

```sh
export STITCH_LOCAL_WORKER=false
export STITCH_DEFAULT_WORKER=any
docker compose up --build -d
```

A mixed deployment keeps the defaults and enrolls one or more additional workers. Choose a worker by name when queueing a selection. The controller finishes validation and publication for each route.

For a native development controller with FFmpeg, FFprobe, ExifTool, Python 3.12+ and Node.js installed:

```sh
uv sync --locked
npm ci --prefix web
npm run build --prefix web
uv run python -m stitch_server controller
```

The native controller reads a provided absolute `STITCH_STATE` or uses `state/` in the checkout. The default password is written to `admin-password` in that directory. Set `STITCH_ADMIN_PASSWORD` before launch to provide an administrator password from your local secret manager. Replacing the password invalidates existing admin sessions. `python -m stitch_server diagnostics` lists the media tools on PATH.

## Network access

Place an HTTPS reverse proxy in front of the loopback-bound controller for remote administration and workers. A minimal Caddy site on the host looks like this:

```caddyfile
stitch.example.net {
    reverse_proxy 127.0.0.1:8000
}
```

Set `STITCH_SECURE_COOKIE=true` before starting the controller behind HTTPS. Give workers the HTTPS base URL and use a certificate trusted by their Python environment. HTTP workers are permitted on loopback. Keep the controller's HTTP port private. The controller ignores forwarded identity headers. Configure any buffering or request size limits at the proxy to accept 4 MiB worker chunks and the chosen maximum manual upload size. Allow 10 seconds for a long-poll response, at least 35 seconds for worker calls, and a longer body timeout for manual multipart uploads.

The UI in **Workers** creates a worker ID and separate revocable token. Copy the token when issued and keep it in a password manager or a worker-local secret store. Each worker initiates its own outbound connections.

## Linux worker

Use native Linux x64 and a checkout at the same protocol version as the controller. Install Python 3.12+, uv, FFmpeg, FFprobe and ExifTool. Enroll a worker in the UI, then run in the foreground from the checkout.

```sh
uv sync --locked --no-dev
read -rsp 'Worker token: ' STITCH_WORKER_TOKEN
export STITCH_WORKER_TOKEN
uv run --locked --no-dev python -m stitch_server worker \
  --controller https://stitch.example.net --id WORKER_ID \
  --mappings /path/to/worker-mappings.json --scratch /path/to/private-scratch
unset STITCH_WORKER_TOKEN
```

Omit `--mappings` for transfer-only workers. Use [the Linux mapping example](../deploy/worker-mappings.linux.json) as a template. A recordings share can be read-only. For shared result return, configure the separate **Shared worker staging** directory. In Compose, create a sibling such as `worker-staging` and set `STITCH_SHARED_STAGING_PATH=/media/worker-staging`. Grant the worker access to that share and map its `staging` ID to the worker's local path. Keep final publication staging private to the controller. With a recordings share and no staging mapping, auto routing reads the original directly and streams the result. A worker does not need the final library path.

## Windows worker

Use a checkout on native Windows x64 with PowerShell, Python 3.12+, `uv`, FFmpeg, FFprobe, and ExifTool on PATH. From the checkout, run `uv sync --locked --no-dev` to install the worker's Python dependencies. Use a compatible NVIDIA driver and the SDK runtime below for stitching. Enroll the worker in **Workers** on the controller and save the ID and token. Run the launcher from a Windows PowerShell console.

```powershell
.\deploy\worker.ps1 -Controller https://stitch.example.net -WorkerId WORKER_ID `
  -SdkHelper C:\private\media-sdk\bin\stitch-sdk-bridge.exe `
  -SdkModels C:\private\media-sdk\bin\models
```

The launcher prompts for the token unless `STITCH_WORKER_TOKEN` is already set. Scratch defaults to `%LOCALAPPDATA%\Insta360StitchServer\scratch`. Set `-Scratch` to use another private writable directory with enough free space for the input and result. In **Workers**, check that the worker is online and reports SDK `3.2.0`. In a mixed deployment, select that worker by name when queueing a probe or stitch. Ctrl+C requests drain. A second interrupt cancels current worker processing. Keep the controller available until the current result is returned.

For shared input with HTTP result return, give the Windows worker account read, list and traverse access to a dedicated recordings share. Test access from the same Windows identity that launches the worker. Save a private mapping file outside the checkout and pass it with `-Mappings C:\private\worker-mappings.json`. Use the logical input ID configured by the controller and a UNC directory. This example uses the default input ID.

```json
{
  "recordings": "\\\\nas\\camera-test-fixtures"
}
```

The controller needs its own read-only view of the same relative paths and file versions. For Compose, use a host mount that the Docker daemon can traverse and container UID 1000 can read. Check the bind mount from inside the isolated controller before queueing real recordings. Use [the Windows mapping example](../deploy/worker-mappings.windows.json) if you also set up separate shared result staging. With just the recordings mapping, auto routing reads via SMB and uploads the result to the controller over HTTP(S). Leave the final library private to the controller. Omit `-Mappings` to stream both input and result.

## User-supplied SDK runtime

Use Media SDK 3.2.0 and InsMetaDataSDK 2.0.2 supplied for the platform. Extract them outside the build context and follow the vendor prerequisites for the native OS. Build for x64. Keep the resulting bridge and SDK runtime private. [Insta360 desktop Media SDK reference](https://insta360develop.github.io/Insta360-Developer_Docs/en/x/desktop/media/)

```sh
cmake -S native -B .local/bridge -DMEDIA_SDK_ROOT=/path/to/media-sdk -DMETADATA_SDK_ROOT=/path/to/metadata-sdk
cmake --build .local/bridge --config Release
```

On Linux, set `STITCH_SDK_HELPER` to the bridge, `STITCH_SDK_MODELS` to the models directory and `LD_LIBRARY_PATH` to the runtime library directories as needed. The Linux bridge was built with GCC 11 and exercised in Ubuntu 22.04 containers on a native Linux NVIDIA host.

On Windows, install Visual Studio with Desktop development with C++ and CMake. In an x64 Visual Studio developer PowerShell, run the build script from the checkout. Use a private, writable extraction of each SDK and stop any worker using the helper before rebuilding. Pass the directories that contain the SDKs' `include`, `lib` and `bin` folders.

```powershell
.\deploy\build-bridge.ps1 -MediaSdk C:\private\media-sdk -MetadataSdk C:\private\metadata-sdk
```

The script builds Release, places `stitch-sdk-bridge.exe` and `InsMetaDataSDK.dll` beside `MediaSDK.dll`, and verifies that the bridge reports protocol `1` and SDK `3.2.0`. Pass the printed executable path and the vendor models directory to the launcher. The bridge uses Microsoft's compatibility definition for mutex construction with the SDK's older app-local MSVC runtime. [Microsoft STL changelog](https://github.com/microsoft/STL/wiki/Changelog#vs-2022-1710)

To check a known supported fixture locally before enrolling, use an isolated copy and set the private paths in your Windows shell. The opt-in test probes, renders, fully decodes and checks metadata repair. Use a fresh checkout with the development dependencies installed via `uv sync --locked`.

```powershell
$env:STITCH_SMOKE_SOURCE = 'C:\private\fixtures\sample.insv'
$env:STITCH_SDK_HELPER = 'C:\private\media-sdk\bin\stitch-sdk-bridge.exe'
uv run --locked pytest tests/test_sdk.py -k opt_in_real_sdk_smoke
```

The GPU Compose override builds the application on Ubuntu 22.04. Media SDK 3.2.0 depends on that userspace, including `libtiff.so.5`. The unmodified Debian Bookworm application image failed to load the SDK. The default CPU/remote-only image still uses Bookworm. The Ubuntu variant keeps all vendor binaries and models in the read-only runtime mount.

Prepare a private runtime directory containing `stitch-sdk-bridge`, `lib/` with the supplied Media SDK libraries and `libInsMetaDataSDK.so`, and `models/` with the supplied models. Keep any library symlinks contained in the bundle. You also need a working NVIDIA Docker runtime and compatible host drivers.

```sh
STITCH_VENDOR_DIR=/path/to/runtime docker compose -f compose.yaml -f deploy/compose.gpu.yaml up --build -d
```

Optional worker environment values `STITCH_GPU_MIN_FREE_MIB` and `STITCH_GPU_ID` enable a machine-selected free VRAM gate using `nvidia-smi`. The first GPU reading is used unless a device is specified. The default has no admission threshold. Missing telemetry under an enabled gate is reported separately from insufficient VRAM.

Run `uv run python tests/compose_smoke.py --sdk-runtime /path/to/runtime` on an isolated Linux Docker host with GPU access to check that the Compose worker can load the SDK and complete a generated flat import and restart. For a real isolated end-to-end render, use the same GPU override with a private test library and queue a known supported fixture with **Validate with full decode** enabled. Verify the resulting file independently before using this setup for your library.

## Settings and moving storage

Precedence is application defaults, saved UI values, optional JSON file named by `STITCH_CONFIG`, then `STITCH_<FIELD>` environment overrides. [The sample config](../deploy/settings.example.json) uses placeholders. External values are marked as deployment-managed in the UI. Restart the controller for external changes and SDK runtime changes. Queue plans keep their saved profile and routing policies.

Keep the logical storage ID and the relative directory structure when remounting. You can configure a matching short identity string in a manually created `.stitch-root` marker on the input filesystem **before** its first scan. This lets a controller recognize that same root across mount identity changes. The controller reads the marker. Without a marker the catalog keys the root to its filesystem identity and treats a new identity as an outage. A verified marker can establish healthy storage when the last original has legitimately been removed.

Before moving mounts, drain the queue, back up state, stop the controller and verify the replacement contents. Prefer changing host mount bindings while preserving paths and IDs inside the controller. If an input root cannot keep its verified identity, configure a new storage ID and inventory it as a new root. Prior output receipts and filename collisions continue to protect the viewing library. Moving a viewing library to a filesystem with different file identities can disable managed removal of the earlier outputs. Keep manual and adopted output disposition records backed up alongside SQLite state.
