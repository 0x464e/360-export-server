"""Prepare and consume the release build inputs without changing the local build interface."""

import argparse
import hashlib
import json
import subprocess
import tarfile
import zipfile
from pathlib import Path

MANIFEST = Path(__file__).with_name("sdk-assets.json")
REPOSITORY = "0x464e/360-export-server-sdk"
VERSIONS = {"media": "3.2.0", "metadata": "2.0.2"}
PLATFORMS = ("linux-amd64", "windows-x64")
LIMIT = 2**31


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archive_sources(platform, sdk, root):
    files = [root / "include"]
    if platform == "linux-amd64":
        files += [root / ("MediaSDK-3.2.0-linux-amd64.deb" if sdk == "media" else "lib/libInsMetaDataSDK.so")]
    elif sdk == "media":
        files += [root / "lib/MediaSDK.lib", root / "bin/models"]
        files.extend(p for p in (root / "bin").glob("*.dll")
                     if p.name.lower() not in {"camerasdk.dll", "insmetadatasdk.dll"})
        if root / "bin/MediaSDK.dll" not in files:
            raise ValueError("Missing Windows MediaSDK.dll")
    else:
        files += [root / "lib/InsMetaDataSDK.lib", root / "bin/InsMetaDataSDK.dll"]
    files.extend(p for p in root.iterdir()
                 if p.name.lower().startswith(("readme", "license", "notice", "copying", "eula", "third-party")))
    for path in files:
        if not path.exists():
            raise FileNotFoundError(path)
    return sorted(files)


def prepare_archive(platform, sdk, source, output):
    tag = f"{sdk}-sdk-{VERSIONS[sdk]}"
    extension = "zip" if platform == "windows-x64" else ("tar" if sdk == "media" else "tar.gz")
    archive = output / f"{tag}-{platform}.{extension}"
    files = archive_sources(platform, sdk, source)
    if extension == "zip":
        with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=3) as bundle:
            for path in files:
                for file in sorted(path.rglob("*")) if path.is_dir() else [path]:
                    if file.is_file():
                        bundle.write(file, file.relative_to(source).as_posix())
    else:
        if archive.exists():
            raise FileExistsError(archive)
        with tarfile.open(archive, "w:gz" if extension == "tar.gz" else "w") as bundle:
            for path in files:
                bundle.add(path, path.relative_to(source).as_posix())
    size = archive.stat().st_size
    if not 0 < size < LIMIT:
        raise ValueError(f"{archive.name} exceeds the GitHub asset limit")
    return {"version": VERSIONS[sdk], "tag": tag, "filename": archive.name, "format": extension,
            "size": size, "sha256": sha256(archive)}


def verify(entry, archive):
    if archive.stat().st_size != entry["size"] or sha256(archive) != entry["sha256"]:
        raise ValueError(f"Size or SHA-256 mismatch for {archive.name}")


def acquire(mode, platform, source, output, manifest_path):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["repository"] != REPOSITORY:
        raise ValueError("Unexpected SDK repository")
    entries = manifest["platforms"][platform]
    if entries.keys() != VERSIONS.keys():
        raise ValueError("Both SDKs must be pinned for the target platform")
    if mode == "download":
        identity = subprocess.check_output(
            ["gh", "api", f"repos/{REPOSITORY}", "--jq", '.full_name + " " + (.private|tostring)'], text=True
        ).strip()
        if identity != f"{REPOSITORY} true":
            raise ValueError("SDK inputs must be hosted in the configured private repository")
    for sdk, entry in sorted(entries.items()):
        if sdk not in VERSIONS or entry["version"] != VERSIONS[sdk]:
            raise ValueError(f"Unexpected {sdk} SDK version")
        if entry["tag"] != f"{sdk}-sdk-{entry['version']}":
            raise ValueError(f"Unexpected release tag for {sdk}")
        filename = entry["filename"]
        if filename != f"{sdk}-sdk-{entry['version']}-{platform}.{entry['format']}":
            raise ValueError(f"Unexpected SDK asset filename {filename}")
        archive = source / filename
        if mode == "download":
            subprocess.run(["gh", "release", "download", entry["tag"], "--repo", REPOSITORY,
                            "--pattern", filename, "--dir", str(source)], check=True)
        verify(entry, archive)
        if mode == "extract":
            root = output / sdk
            root.mkdir()
            if entry["format"] == "zip":
                with zipfile.ZipFile(archive) as bundle:
                    bundle.extractall(root)
            else:
                with tarfile.open(archive) as bundle:
                    bundle.extractall(root, filter="data")
            archive_sources(platform, sdk, root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pack = commands.add_parser("prepare")
    pack.add_argument("output", type=Path)
    for platform in PLATFORMS:
        for sdk in VERSIONS:
            pack.add_argument(f"--{platform}-{sdk}", type=Path, required=True)
    for mode in ("download", "extract"):
        command = commands.add_parser(mode)
        command.add_argument("platform", choices=PLATFORMS)
        command.add_argument("archives", type=Path)
        command.add_argument("--manifest", type=Path, default=MANIFEST)
        if mode == "extract":
            command.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "prepare":
        args.output.mkdir(parents=True, exist_ok=True)
        manifest = {"repository": REPOSITORY, "platforms": {}}
        for platform in PLATFORMS:
            manifest["platforms"][platform] = {
                sdk: prepare_archive(platform, sdk, getattr(args, f"{platform}_{sdk}".replace("-", "_")), args.output)
                for sdk in VERSIONS
            }
        (args.output / MANIFEST.name).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    elif args.command == "download":
        args.archives.mkdir(parents=True, exist_ok=True)
        acquire(args.command, args.platform, args.archives, None, args.manifest)
    else:
        args.output.mkdir(parents=True, exist_ok=True)
        acquire(args.command, args.platform, args.archives, args.output, args.manifest)


if __name__ == "__main__":
    main()
