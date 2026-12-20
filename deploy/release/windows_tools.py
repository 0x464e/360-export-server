"""Acquire public Windows packaging inputs and preserve their upstream notices."""

import argparse
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

from sdk_inputs import sha256

MANIFEST = Path(__file__).with_name("windows-tools.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--archives", type=Path, help="Reuse locally downloaded archives after verification")
    args = parser.parse_args()
    args.destination.mkdir(parents=True, exist_ok=True)
    inputs = json.loads(MANIFEST.read_text(encoding="utf-8"))
    notices = args.destination / "tool-notices"
    notices.mkdir()
    shutil.copyfile(MANIFEST, notices / MANIFEST.name)
    for name, entry in inputs.items():
        archive = (args.archives or args.destination) / entry["filename"]
        if args.archives is None:
            request = urllib.request.Request(entry["url"], headers={"User-Agent": "360-export-server release builder"})
            with urllib.request.urlopen(request, timeout=90) as response, archive.open("xb") as stream:
                shutil.copyfileobj(response, stream)
        if sha256(archive) != entry["sha256"]:
            raise ValueError(f"{archive.name} has an unexpected SHA-256")
        if name == "python":
            shutil.copyfile(archive, args.destination / "python-embed.zip")
        else:
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(args.destination)
            root = args.destination / archive.stem
            tools = root / ("bin" if name == "ffmpeg" else "exiftool_files")
            for file in (root if name == "ffmpeg" else tools).iterdir():
                if file.is_file() and file.name.lower().startswith(("license", "copying", "readme", "windows_exiftool")):
                    dest = notices / name
                    dest.mkdir(exist_ok=True)
                    shutil.copyfile(file, dest / file.name)
            root.rename(args.destination / name)


if __name__ == "__main__":
    main()
