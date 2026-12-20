#!/usr/bin/env bash
# Build and test the same local image. Only the full target receives private contexts.
set -euo pipefail

target=$1 arch=$2 image=$3
version=$(uv run --locked python deploy/release/version.py)
revision=$(git rev-parse HEAD)
args=()
smoke=()
description="360-export-server controller for external workers"
licenses="MIT"
case "$target/$arch" in
  controller/amd64|controller/arm64) ;;
  full/amd64)
    : "${SDK_ROOT:?Set SDK_ROOT to the prepared input directory}"
    args+=(--build-context "media_sdk=$SDK_ROOT/media" --build-context "metadata_sdk=$SDK_ROOT/metadata")
    smoke+=(--full --no-gpu)
    description="360-export-server controller and Insta360 GPU worker"
    licenses="MIT AND LicenseRef-Insta360-SDK"
    ;;
  *) exit 2 ;;
esac
docker buildx build --load --platform "linux/$arch" --target "$target" --tag "$image" \
  --label "org.opencontainers.image.source=https://github.com/0x464e/360-export-server" \
  --label "org.opencontainers.image.revision=$revision" --label "org.opencontainers.image.version=$version" \
  --label "org.opencontainers.image.description=$description" --label "org.opencontainers.image.licenses=$licenses" \
  "${args[@]}" .
uv run --locked python tests/compose_smoke.py "${smoke[@]}" --platform "linux/$arch" --image "$image"
docker image inspect --format 'Verified {{.Os}}/{{.Architecture}} image {{.Id}} at {{.Size}} bytes' "$image"
