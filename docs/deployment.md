# Deployment

## Choose a Linux image

Use the slim controller on Linux amd64 or ARM64 when all jobs go to external workers. The image includes Python, the web interface, and the media tools used for validation and publication. It exposes no local worker and cannot execute local jobs. An ARM64 controller can use a separate x64 rendering worker.

Use the full Linux x64 image for local GPU rendering, a mixed installation, or a Linux worker connected to a separate controller. It includes the Media SDK, metadata SDK, models, bridge, Python, and validation tools. A rendering host needs a supported NVIDIA GPU, driver, and NVIDIA Container Toolkit. [NVIDIA setup guide](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)

Run from the directory with the Compose files. The commands below refer to the local image names from [the build guide](building.md). Set `EXPORT360_IMAGE` if you load or pull the corresponding image under another tag.

```sh
export EXPORT360_INPUT_DIR=/path/to/recordings
export EXPORT360_LIBRARY_PARENT=/path/to/destination
docker compose up -d
```

For the full image and local GPU access, use the same paths and start with the GPU override.

```sh
docker compose -f compose.yaml -f deploy/compose.gpu.yaml up -d
```

The full image enables its local worker by default. You can also enroll remote workers and select them by name. Open [the local controller](http://127.0.0.1:8000) and sign in with the password from `docker compose exec server cat /state/admin-password`. For a custom administrator password, set `EXPORT360_ADMIN_PASSWORD` through your deployment's secret management. Replacing it invalidates existing admin sessions.

Use one controller instance and put its writable `/state` volume on local storage. SQLite WAL requires processes on the same host. Back up the entire state directory with the controller stopped, or use SQLite's backup API. [SQLite write-ahead logging](https://sqlite.org/wal.html)

The destination must have two existing children, `library` and `staging`, on the same filesystem. Grant container UID 1000 read access to recordings and write access to the destination children. Compose mounts the recordings read-only. Expose only `library` to Immich. The controller uses hard links for no-clobber publication, so check an isolated output before connecting a library on a new filesystem.

Use **Finish and stop server** to drain. If you stop the containers yourself, use **Finish current work** and wait for **Safe to stop** first. Start again with the same Compose project to reuse the catalog. Select **Resume queue** when ready.

## Network access

Place an HTTPS reverse proxy in front of the loopback-bound controller for remote administration and workers. A minimal Caddy site on the host looks like this.

```caddyfile
export.example.net {
    reverse_proxy 127.0.0.1:8000
}
```

Set `EXPORT360_SECURE_COOKIE=true` before starting the controller behind HTTPS. Give workers the HTTPS base URL and use a certificate trusted by their Python environment. HTTP workers are permitted on loopback. Keep the controller's HTTP port private. The controller ignores forwarded identity headers. Configure any buffering or request size limits at the proxy to accept 4 MiB worker chunks and the chosen maximum manual upload size. Allow 10 seconds for a long-poll response, at least 35 seconds for worker calls, and a longer body timeout for manual multipart uploads.

Create the worker in **Workers** on the controller. Copy the ID and token when issued. Each worker initiates its own outbound connections.

## External Linux worker

Run the full image in worker mode. Put `EXPORT360_WORKER_TOKEN=WORKER_TOKEN` in a private environment file. A named volume keeps worker scratch separate from the controller and viewing library.

```sh
docker run --rm --init --gpus all \
  --env NVIDIA_DRIVER_CAPABILITIES=compute,video,graphics,utility \
  --env-file /path/to/private-worker.env \
  --volume export360-scratch:/scratch \
  360-export-server:full worker --controller https://export.example.net --id WORKER_ID
```

The worker streams inputs and results by default. For direct reads, bind-mount the recordings read-only and a [worker mapping file](../deploy/worker-mappings.linux.json), then pass its container path with `--mappings`. Map only the input ID to continue returning results through the controller. For shared result return, expose a separate **Shared worker staging** directory to both systems and map its staging ID. The worker needs no access to the final library. Ctrl+C drains the worker.

Optional values `EXPORT360_GPU_MIN_FREE_MIB` and `EXPORT360_GPU_ID` set a free VRAM threshold using driver telemetry. With no threshold, the worker uses the GPU made available by Docker.

## Standalone Windows app

Extract the standalone x64 ZIP and double-click **Start 360-export-server.cmd**. The controller starts with its local worker enabled and opens the existing web UI at [the local controller](http://127.0.0.1:8000). Use the administrator password shown in the console. The ZIP includes the runtime, SDK, and media tools. Local GPU rendering needs a supported GPU and Windows driver.

In **Settings**, enter the recordings folder and two existing folders for the viewing library and private staging. Keep the recordings read-only. Use a single local NTFS volume for the library and staging, and keep both separate from recordings. Shared and network publication filesystems require their own hard-link and recovery verification.

Use **Finish and stop server** in **History** to drain and stop the app. Select **Resume queue** after restarting. The catalog and administrator password are under `%LOCALAPPDATA%\360-export-server\controller`, so extracting an update to a new folder preserves them. For another local port or to open the browser yourself, run `"Start 360-export-server.cmd" --port 8001 --no-browser` from Command Prompt. Use the HTTPS setup above if other machines need to connect.

## External Windows worker

Extract the complete x64 ZIP and double-click **Start worker.cmd**. Enter the controller's HTTPS URL, worker ID and token when prompted. Later launches use the saved enrollment. Use **Configure worker.cmd** to replace enrollment and start a worker with the new details. Stop any running worker before reconfiguring. Ctrl+C drains the worker.

The ZIP includes native Python, locked dependencies, FFmpeg, FFprobe, ExifTool, the bridge, the SDK and the models. Use a supported NVIDIA GPU and compatible Windows driver. The launcher finds its tools inside the extracted folder.

The worker stores `worker.json`, any optional `mappings.json`, and `scratch` under `%LOCALAPPDATA%\360-export-server`. The token is protected for the current Windows user using Windows data protection. Updates can be extracted to a new folder and reuse the saved enrollment. Keep space under `scratch` for the largest input and result.

For real UNC reads with HTTPS result return, use a dedicated read-only Windows identity and save `mappings.json` in that local app data directory. The key must match the controller's input storage ID.

```json
{
  "recordings": "\\\\nas\\camera-test-fixtures"
}
```

The controller needs its own read-only view of the same relative paths and file versions. Use a host mount the Docker daemon can traverse and container UID 1000 can read. The [mapping example](../deploy/worker-mappings.windows.json) also shows a separate shared-staging route.

## Settings and moving storage

Precedence is application defaults, saved UI values, optional JSON file named by `EXPORT360_CONFIG`, then `EXPORT360_<FIELD>` environment overrides. [The sample config](../deploy/settings.example.json) uses placeholders. External values are marked as deployment-managed in the UI. Restart the controller for external changes and SDK runtime changes. Queue plans keep their saved profile and routing policies.

Keep the logical storage ID and the relative directory structure when remounting. You can configure a matching short identity string in a manually created `.stitch-root` marker on the input filesystem **before** its first scan. This lets a controller recognize that same root across mount identity changes. The controller reads the marker. Without a marker the catalog keys the root to its filesystem identity and treats a new identity as an outage. A verified marker can establish healthy storage when the last original has legitimately been removed.

Before moving mounts, drain the queue, back up state, stop the controller and verify the replacement contents. Prefer changing host mount bindings while preserving paths and IDs inside the controller. If an input root cannot keep its verified identity, configure a new storage ID and inventory it as a new root. Prior output receipts and filename collisions continue to protect the viewing library. Moving a viewing library to a filesystem with different file identities can disable managed removal of the earlier outputs. Keep manual and adopted output disposition records backed up alongside SQLite state.
