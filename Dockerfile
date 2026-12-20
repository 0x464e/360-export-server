# syntax=docker/dockerfile:1
FROM --platform=$BUILDPLATFORM node:24-bookworm-slim AS web
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci
COPY web/index.html web/tsconfig.json web/vite.config.ts ./
COPY web/src/ ./src/
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.11 AS uv

FROM ubuntu:22.04 AS full-dependencies
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_PREFERENCE=only-managed \
    UV_LINK_MODE=copy UV_PYTHON_CACHE_DIR=/root/.cache/uv/python
WORKDIR /build
RUN --mount=type=cache,target=/root/.cache/uv uv python install --no-bin 3.12
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project --python 3.12

FROM ubuntu:22.04 AS sdk-system
RUN apt-get update && apt-get install -y --no-install-recommends \
    libegl1 libgl1 libglfw3 libvulkan1 libtiff5 libjpeg-turbo8 libpng16-16 \
    libgtk-3-0 libdc1394-25 libopenblas0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

FROM ubuntu:22.04 AS sdk-runtime
# CameraSDK is for camera control. The bridge only uses Media SDK and InsMetaDataSDK.
RUN --mount=type=bind,from=media_sdk,target=/media \
    --mount=type=bind,from=metadata_sdk,target=/metadata \
    set -eux; \
    dpkg-deb --extract /media/MediaSDK-3.2.0-linux-amd64.deb /tmp/sdk; \
    vendor=/tmp/sdk/opt/MediaSDK-3.2.0-linux; \
    runtime=/opt/360-export-server/sdk; \
    mkdir -p "$runtime/lib"; \
    cp -a "$vendor"/lib/*.so* "$runtime/lib/"; \
    rm -f "$runtime/lib/libCameraSDK.so"; \
    cp -a "$vendor/bin/models" "$runtime/"; \
    test -n "$(find "$runtime/models" -maxdepth 1 -type f -name '*.ins' -size +0c -print -quit)"; \
    install -m 0644 /metadata/lib/libInsMetaDataSDK.so "$runtime/lib/"; \
    mkdir -p "$runtime/notices/media" "$runtime/notices/metadata"; \
    for source in /media "$vendor"; do \
        find "$source" -maxdepth 1 -type f \( -iname 'license*' -o -iname 'notice*' -o -iname 'readme*' \
            -o -iname 'copying*' -o -iname 'eula*' \) -exec cp -n {} "$runtime/notices/media/" \;; \
    done; \
    find /metadata -maxdepth 1 -type f \( -iname 'license*' -o -iname 'notice*' -o -iname 'readme*' \
        -o -iname 'copying*' -o -iname 'eula*' \) -exec cp {} "$runtime/notices/metadata/" \;; \
    rm -rf /tmp/sdk

FROM sdk-system AS sdk-build
RUN apt-get update && apt-get install -y --no-install-recommends cmake g++ make \
    && rm -rf /var/lib/apt/lists/*
COPY native/ /build/native/
RUN --mount=type=bind,from=media_sdk,target=/media \
    --mount=type=bind,from=metadata_sdk,target=/metadata \
    --mount=type=bind,from=sdk-runtime,source=/opt/360-export-server/sdk,target=/sdk \
    set -eux; \
    cmake -S /build/native -B /build/bridge -DCMAKE_BUILD_TYPE=Release -DCMAKE_SKIP_RPATH=ON \
        -DMEDIA_HEADERS=/media/include -DMEDIA_LIBRARY=/sdk/lib/libMediaSDK.so \
        -DMETADATA_SDK_ROOT=/metadata; \
    cmake --build /build/bridge --parallel 2; \
    install -Dm 0755 /build/bridge/stitch-sdk-bridge /out/bridge

FROM sdk-system AS full
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libimage-exiftool-perl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home exporter \
    && install -d -o exporter -g exporter -m 700 /state /scratch
# Keep the vendor runtime layer independent of application and bridge changes.
COPY --link --from=sdk-runtime /opt/360-export-server/sdk/ /opt/360-export-server/sdk/
COPY --from=sdk-build /out/bridge /opt/360-export-server/sdk/bridge
COPY --chmod=0755 deploy/bridge-linux.sh /opt/360-export-server/sdk/stitch-sdk-bridge
COPY --link --from=full-dependencies /opt/python/ /opt/python/
COPY --link --from=full-dependencies /opt/venv/ /opt/venv/
COPY --link --from=web /build/dist /app/web/dist/
COPY LICENSE THIRD_PARTY_NOTICES.md /app/
COPY export_server/*.py /app/export_server/
COPY export_server/migrations/*.sql /app/export_server/migrations/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 EXPORT360_STATE=/state EXPORT360_WEB=/app/web/dist \
    EXPORT360_WORKER_SCRATCH=/scratch \
    EXPORT360_SDK_HELPER=/opt/360-export-server/sdk/stitch-sdk-bridge
WORKDIR /app
USER exporter
EXPOSE 8000
ENTRYPOINT ["/opt/venv/bin/python", "-m", "export_server"]
CMD ["controller", "--host", "0.0.0.0"]

FROM alpine:3.25 AS controller-base

# The controller needs target-platform musllinux wheels and a musl interpreter.
FROM controller-base AS controller-dependencies
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_PREFERENCE=only-managed \
    UV_LINK_MODE=copy UV_PYTHON_CACHE_DIR=/root/.cache/uv/python
WORKDIR /build
RUN --mount=type=cache,target=/root/.cache/uv uv python install --no-bin 3.12
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project --no-build --python 3.12

FROM controller-base AS controller-licenses
RUN apk add --no-cache spdx-licenses-text

FROM controller-base AS controller
RUN apk add --no-cache ca-certificates exiftool ffmpeg \
    && adduser -D -u 1000 exporter \
    && chmod 0755 /home/exporter \
    && install -d -o exporter -g exporter -m 700 /state
COPY --link --from=controller-dependencies /opt/python/ /opt/python/
COPY --link --from=controller-dependencies /opt/venv/ /opt/venv/
COPY --link --from=web /build/dist /app/web/dist/
COPY LICENSE THIRD_PARTY_NOTICES.md /app/
COPY --from=controller-licenses /usr/share/spdx/text/Artistic-1.0-Perl.txt /usr/share/spdx/text/GPL-2.0-only.txt \
    /usr/share/spdx/text/GPL-3.0-only.txt /usr/share/spdx/text/LGPL-2.1-only.txt \
    /usr/share/spdx/text/LGPL-3.0-only.txt /app/licenses/
COPY export_server/__init__.py export_server/__main__.py export_server/app.py export_server/catalog.py \
    export_server/config.py export_server/db.py export_server/media.py export_server/notifications.py \
    export_server/operations.py export_server/queue.py export_server/sdk.py export_server/storage.py /app/export_server/
COPY export_server/migrations/*.sql /app/export_server/migrations/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 EXPORT360_STATE=/state EXPORT360_WEB=/app/web/dist
WORKDIR /app
USER exporter
EXPOSE 8000
ENTRYPOINT ["/opt/venv/bin/python", "-m", "export_server"]
CMD ["controller", "--host", "0.0.0.0"]
