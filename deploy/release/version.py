"""Check the application version consumed by the release builders."""

import json
import re
import sys
import tomllib
from pathlib import Path


def application_version(root: Path) -> str:
    def read_json(name: str) -> dict:
        return json.loads((root / name).read_text(encoding="utf-8"))

    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    locked = [pkg["version"] for pkg in lock["package"]
              if pkg["name"] == project["name"] and pkg["source"] == {"virtual": "."}]
    npm = read_json("web/package-lock.json")
    version = project["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or locked != [version]:
        raise ValueError("Invalid project version or uv.lock root version mismatch")
    if any(v != version for v in (read_json("web/package.json")["version"],
                                  npm["version"], npm["packages"][""]["version"])):
        raise ValueError("npm lock or frontend version mismatch")
    released = read_json(".release-please-manifest.json")
    if released and released != {".": version}:
        raise ValueError("Release Please manifest version mismatch")
    return version


if __name__ == "__main__":
    print(application_version(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()))
