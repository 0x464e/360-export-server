FROM node:24-bookworm-slim AS web
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/index.html web/tsconfig.json web/vite.config.ts ./
COPY web/src/ ./src/
RUN npm run build

FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PYTHONUNBUFFERED=1 STITCH_STATE=/state STITCH_WEB=/app/web/dist
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libimage-exiftool-perl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home stitch \
    && install -d -o stitch -g stitch -m 700 /state
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY stitch_server/*.py ./stitch_server/
COPY stitch_server/migrations/*.sql ./stitch_server/migrations/
COPY --from=web /build/dist ./web/dist/
USER stitch
EXPOSE 8000
ENTRYPOINT ["/opt/venv/bin/python", "-m", "stitch_server"]
CMD ["controller", "--host", "0.0.0.0"]
