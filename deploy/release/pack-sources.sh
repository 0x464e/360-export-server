#!/usr/bin/env bash
# Package the reviewed corresponding-source tree into GitHub-sized release assets.
set -euo pipefail

source_tree=$(realpath "$1")
destination=$(realpath -m "$2")
version=$3
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
[[ -s "$source_tree/README.md" ]]
case "$destination/" in
  "$source_tree/"*) echo 'Keep the output outside the source tree' >&2; exit 2 ;;
esac
mkdir "$destination"
tar -C "$source_tree" -czf - . | split -b 1G -d -a 3 - "$destination/corresponding-source-$version.tar.gz.part-"
cd "$destination"
sha256sum corresponding-source-* > SHA256SUMS.txt
