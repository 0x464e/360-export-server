#!/usr/bin/env bash
# Record exact binary and source package identities without including SDK build inputs.
set -euo pipefail

docker image inspect -f '{{.Id}} {{.Architecture}} {{json .Config.Labels}}' "$1"
docker run --rm --entrypoint sh "$1" -ec '
  cat /etc/os-release
  if command -v apk >/dev/null; then
    cat /etc/apk/repositories
    awk "/^[PVLAoc]:/ || /^$/" /lib/apk/db/installed
  else
    dpkg-query -W -f="\${binary:Package}\t\${Version}\t\${source:Package}\t\${source:Version}\t\${Architecture}\n"
  fi
  ffmpeg -buildconf 2>&1
  exiftool -ver
  /opt/venv/bin/python -VV
  /opt/venv/bin/python -c '"'"'from importlib.metadata import distributions; print(sorted((d.metadata["Name"], d.version) for d in distributions()))'"'"'
'
