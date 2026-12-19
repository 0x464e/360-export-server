# Contributor guidance

Read README.md and docs/implementation-status.md. Optionally read .local/DEVELOPMENT.md for private machine-specific context. Keep that content out of commits, build contexts, logs and examples.

- The controller owns persistent state and final publication. Workers run bounded attempts against immutable job plans. Preserve local-only, remote-only and mixed operation.
- Treat original media as read-only. Validate before publication. Protect manual results. Never infer deletions from a failed scan.
- Keep SDK archives, vendor headers, keys, personal samples and private logs out of Git and the ordinary Docker context. Only the designated full image and Windows ZIP bundle the required SDK runtime and models. Public tests use synthetic fixtures.
- A zero exit code alone is insufficient. Verify the resulting media. Record unsupported combinations explicitly.
- Keep queue migrations, protocol compatibility, recovery tests and deployment docs current. Add regressions for changed behavior.
- Run relevant tests and builds before reporting completion. State which operating systems, GPUs and SDK paths were actually exercised.

Python controller and worker code live in `export_server/`, SQL migrations in `export_server/migrations/`, the UI in `web/`, and isolated tests in `tests/`. Use `uv sync --locked`, `uv run pytest`, `uv run ruff check`, and `npm ci --prefix web && npm run build --prefix web`.
