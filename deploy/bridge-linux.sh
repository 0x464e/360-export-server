#!/bin/sh
set -eu
runtime=/opt/360-export-server/sdk
# Keep the SDK's app-local libraries away from Python and the system media tools.
export LD_LIBRARY_PATH="$runtime/lib"
exec "$runtime/bridge" "$@"
