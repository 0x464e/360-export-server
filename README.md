# Insta360 Stitch Server

A self-hosted import and stitching tool for Insta360 X5 and X6 recordings. Scan a folder of media, choose recordings and a worker, and publish validated viewing copies to a separate directory for an Immich external library.

The default service runs the controller, web UI and local worker together. It can copy an explicitly approved flat MP4 without a GPU or Insta360 SDK. Panorama stitching requires a user-supplied Media SDK runtime. See the [implementation status](docs/implementation-status.md) for verified paths and pending hardware checks.

## Try it with an isolated recording

Use Docker Compose and FFmpeg on a Linux development host. These paths are ignored by Git.

```sh
mkdir -p media/input/demo media/destination/library media/destination/staging
ffmpeg -n -f lavfi -i testsrc2=size=128x72:rate=30 -t 2 -c:v mpeg4 media/input/demo/sample.mp4
docker compose up --build -d
docker compose exec stitch cat /state/admin-password
```

Open [the local controller](http://127.0.0.1:8000), sign in, and save setup with the mounted folders. Scan and let the stability window elapse. Select `demo/sample.mp4`, choose **Local**, and confirm the flat copy. The result appears under `media/destination/library/demo/`. Check **History** for the validation result.

Use **Finish and stop server** to drain and stop the process, or use **Finish current work** and wait for **Safe to stop** before running `docker compose down`. The catalog stays in the Compose volume, so starting again preserves prior imports, dispositions and settings. After using the drain control, select **Resume queue** when ready to start another batch.

## Deploy and develop

- [Deployment and worker setup](docs/deployment.md) covers local, mixed and remote-only setups, Linux and Windows launchers, storage layout, and HTTPS.
- [Media and operations](docs/operations.md) describes eligibility, validation, profiles, scheduling, recovery, manual results, and Immich.
- [Implementation status](docs/implementation-status.md) records runnable checks and hardware verification.
- [Contributor guidance](AGENTS.md) describes repository conventions and private development notes.
