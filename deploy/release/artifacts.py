"""Write release receipts and stage or promote validated bundles."""

import argparse
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from sdk_inputs import LIMIT, sha256

IMAGE = "docker.io/0x464e/360-export-server"
TARGETS = ("full-amd64", "controller-amd64", "controller-arm64", "windows-x64")
REPO = "0x464e/360-export-server"


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class Draft:
    def __init__(self, tag, commit):
        self.tag = tag
        self.commit = commit
        self.repo = REPO
        self.options = ("--repo", self.repo)
        info = json.loads(output("gh", "release", "view", tag, *self.options, "--json", "databaseId,isDraft"))
        if not info["isDraft"]:
            raise ValueError(f"{tag} must be a draft release")
        self.id = info["databaseId"]
        tagged = output("git", "rev-parse", f"refs/tags/{tag}^{{commit}}")
        if tagged != commit:
            raise ValueError(f"Tag {tag} does not match the requested commit")

    def assets(self):
        items = json.loads(output("gh", "api", "--paginate", "--slurp",
                                  f"repos/{self.repo}/releases/{self.id}/assets"))
        return {asset["name"]: asset for page in items for asset in page}

    def download(self, name, destination):
        run("gh", "release", "download", self.tag, *self.options, "--pattern", name, "--dir", str(destination))
        return destination / name

    def upload(self, *files):
        if files:
            run("gh", "release", "upload", self.tag, *self.options, *map(str, files))

    def receipt(self, target, destination, assets, promoted=False):
        name = f"receipt-{target}.json"
        path = self.download(name, destination)
        verify_remote(assets[name], sha256(path))
        data = json.loads(path.read_text(encoding="utf-8"))
        if (data["commit"], data["tag"], data["target"]) != (self.commit, self.tag, target):
            raise ValueError(f"Invalid receipt for {target}")
        for item, digest in data["files"].items():
            if promoted and item in data.get("parts", []) and item not in assets:
                continue
            verify_remote(assets[item], digest)
        validate_receipt(target, self.tag[1:], data)
        return path, data


def verify_remote(asset, digest):
    if asset.get("state") != "uploaded" or asset.get("digest") != "sha256:" + digest:
        raise ValueError(f"Remote SHA-256 mismatch for {asset['name']}")


def validate_receipt(target, version, data):
    if target == "windows-x64":
        expected = {name for kind in ("server", "worker")
                    for name in (f"360-export-{kind}-{version}-win-x64.zip", f"inventory-windows-{kind}.json")}
        if set(data["files"]) != expected:
            raise ValueError("Both portable ZIPs are required")
        return
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", data["image_id"]):
        raise ValueError(f"Invalid image content ID for {target}")
    parts = data["parts"]
    expected = [f"staged-{target}-{i:03d}.tar.gz.part" for i in range(len(parts))]
    if parts != expected or not parts or set(data["files"]) != {*expected, f"inventory-{target}.txt"}:
        raise ValueError(f"Invalid saved image parts for {target}")


def stage(draft, args):
    root, target = args.directory, args.target
    root.mkdir(parents=True, exist_ok=True)
    data = {"tag": draft.tag, "commit": draft.commit, "target": target}
    if target == "windows-x64":
        files = sorted([*root.glob("*.zip"), *root.glob("inventory-windows-*.json")])
    else:
        platform = "linux/" + target.rsplit("-", 1)[1]
        info = json.loads(output("docker", "image", "inspect", args.image))[0]
        if (info["Config"]["Labels"]["org.opencontainers.image.revision"], info["Architecture"]) != (
            draft.commit, platform.split("/")[1]
        ):
            raise ValueError("Unexpected validated image identity")
        data["image_id"] = info["Id"]
        manifest = root / f"inventory-{target}.txt"
        with manifest.open("w", encoding="utf-8") as stream:
            run("bash", str(Path(__file__).with_name("inventory.sh")), args.image, stdout=stream)
        parts = save_image(args.image, target, root)
        data["parts"] = [part.name for part in parts]
        files = [manifest, *parts]
    if any(not 0 < file.stat().st_size < LIMIT for file in files):
        raise ValueError("A staged file is empty or reaches the 2 GiB asset limit")
    data["files"] = {file.name: sha256(file) for file in files}
    validate_receipt(target, draft.tag[1:], data)
    existing = draft.assets()
    for name in set(existing) & set(data["files"]):
        verify_remote(existing[name], data["files"][name])
    draft.upload(*(file for file in files if file.name not in existing))
    uploaded = draft.assets()
    for name, digest in data["files"].items():
        verify_remote(uploaded[name], digest)
    receipt = root / f"receipt-{target}.json"
    write_json(receipt, data)
    draft.upload(receipt)


def save_image(image, target, root):
    with subprocess.Popen(["docker", "save", image], stdout=subprocess.PIPE) as saved:
        with subprocess.Popen(["gzip", "-1"], stdin=saved.stdout, stdout=subprocess.PIPE) as compressed:
            saved.stdout.close()
            parts = []
            remaining = 0
            stream = None
            try:
                while block := compressed.stdout.read(1024**2):
                    if not remaining:
                        if stream:
                            stream.close()
                        parts.append(root / f"staged-{target}-{len(parts):03d}.tar.gz.part")
                        stream = parts[-1].open("xb")
                        remaining = 1024
                    stream.write(block)
                    remaining -= 1
            finally:
                if stream:
                    stream.close()
            if compressed.wait() or saved.wait():
                raise RuntimeError(f"Could not save {image}")
            return parts


def registry_manifest(ref):
    service = "registry.docker.io"
    repo = IMAGE.removeprefix("docker.io/")
    query = urllib.parse.urlencode({"service": service, "scope": f"repository:{repo}:pull"})
    with urllib.request.urlopen(f"https://auth.docker.io/token?{query}", timeout=30) as response:
        token = json.load(response)["token"]
    request = urllib.request.Request(f"https://registry-1.docker.io/v2/{repo}/manifests/{ref}", headers={
        "Authorization": f"Bearer {token}",
        "Accept": ", ".join(["application/vnd.oci.image.index.v1+json",
                             "application/vnd.docker.distribution.manifest.list.v2+json",
                             "application/vnd.oci.image.manifest.v1+json",
                             "application/vnd.docker.distribution.manifest.v2+json"]),
    })
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.headers["Docker-Content-Digest"], json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None, None
        raise


def push_image(draft, root, receipt):
    for name in receipt["parts"]:
        path = draft.download(name, root)
        if sha256(path) != receipt["files"][name]:
            raise ValueError(f"SHA-256 mismatch for {name}")
    with subprocess.Popen(["docker", "load"], stdin=subprocess.PIPE) as load:
        for name in receipt["parts"]:
            with (root / name).open("rb") as stream:
                while block := stream.read(8 * 1024**2):
                    load.stdin.write(block)
            (root / name).unlink()
        load.stdin.close()
        if load.wait():
            raise RuntimeError("Docker failed to load the staged image")
    image_id = receipt["image_id"]
    target = receipt["target"]
    # This transfer tag is unique to the config ID. Existing identical images can be reused on retry.
    staging = f"transfer-{target}-{image_id.split(':')[1]}"
    digest, manifest = registry_manifest(staging)
    if not digest:
        run("docker", "tag", image_id, f"{IMAGE}:{staging}")
        run("docker", "push", f"{IMAGE}:{staging}")
        digest, manifest = registry_manifest(staging)
    if not digest or manifest["config"]["digest"] != image_id:
        raise ValueError(f"Registry config digest differs from the validated {target} image")
    return digest


def promote_tag(tag, digests, rolling=False):
    digest, manifest = registry_manifest(tag)
    def matches_manifest(digest, manifest):
        if not digest:
            return False
        if len(digests) == 1:
            return digest == digests[0]
        platforms = {(m["platform"]["os"], m["platform"]["architecture"]): m["digest"]
                     for m in manifest.get("manifests", [])}
        return platforms == {("linux", "amd64"): digests[0], ("linux", "arm64"): digests[1]}

    matches = matches_manifest(digest, manifest)
    if matches:
        return digest
    if digest and not rolling:
        raise ValueError(f"Versioned Docker tag already references different content: {tag}")
    args = ("--prefer-index=false",) if len(digests) == 1 else ()
    run("docker", "buildx", "imagetools", "create", *args, "--tag", f"{IMAGE}:{tag}",
        *(f"{IMAGE}@{d}" for d in digests))
    digest, manifest = registry_manifest(tag)
    if not matches_manifest(digest, manifest):
        raise ValueError(f"Docker Hub verification failed for {tag}")
    return digest


def publish(draft, root):
    root.mkdir(parents=True, exist_ok=True)
    assets = draft.assets()
    review_path = draft.download("release-review.json", root)
    verify_remote(assets[review_path.name], sha256(review_path))
    review = json.loads(review_path.read_text(encoding="utf-8"))
    if review.get("license_reviewed") is not True or review.get("security_reviewed") is not True:
        raise ValueError("The exact draft requires security and redistribution review")
    if review["commit"] != draft.commit or not all(review["gpu_validation"].get(system) for system in
                                                  ("linux-rtx-2070-super", "windows-rtx-5090")):
        raise ValueError("The exact draft requires Linux and Windows GPU validation evidence")
    if not review["source_assets"] or any(not name.startswith("corresponding-source-")
                                          for name in review["source_assets"]):
        raise ValueError("Corresponding source bundles are required")
    for name, digest in review["source_assets"].items():
        verify_remote(assets[name], digest)
    version = draft.tag[1:]
    existing_releases = json.loads(output("gh", "release", "list", *draft.options, "--limit", "100",
                                          "--json", "tagName,isDraft,isPrerelease"))
    if any(not item["isDraft"] and not item["isPrerelease"]
           and re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", item["tagName"])
           and tuple(map(int, item["tagName"][1:].split("."))) > tuple(map(int, version.split(".")))
           for item in existing_releases):
        raise ValueError("A newer stable release already owns the rolling tags")

    checkpoint = "docker-promotion.json"
    promoted = checkpoint in assets
    receipts = {}
    for target in TARGETS:
        path, receipt = draft.receipt(target, root, assets, promoted)
        if review["receipts"][target] != sha256(path):
            raise ValueError(f"Release review is for different {target} artifacts")
        receipts[target] = receipt

    allowed = {"release-review.json", "release-inventory.json", "SHA256SUMS.txt",
               "360-export-server-compose.zip", checkpoint, *review["source_assets"]}
    for target, receipt in receipts.items():
        allowed.update({f"receipt-{target}.json", *receipt["files"]})
    if unexpected := set(assets) - allowed:
        raise ValueError(f"Remove unexpected draft assets before publishing: {sorted(unexpected)}")
    if promoted:
        record = draft.download(checkpoint, root)
        verify_remote(assets[checkpoint], sha256(record))
        ledger = json.loads(record.read_text(encoding="utf-8"))
        if ledger["commit"] != draft.commit or ledger["receipts"] != review["receipts"]:
            raise ValueError("The promotion checkpoint does not match the reviewed artifacts")
        images = ledger["images"]
        for target, digest in images.items():
            if registry_manifest(digest)[1]["config"]["digest"] != receipts[target]["image_id"]:
                raise ValueError(f"Registry config mismatch during recovery: {target}")
    else:
        images = {target: push_image(draft, root, receipts[target]) for target in TARGETS if target != "windows-x64"}
    controller = [images["controller-amd64"], images["controller-arm64"]]
    full = [images["full-amd64"]]
    promoted = {version: promote_tag(version, full), f"{version}-controller": promote_tag(f"{version}-controller", controller)}
    if checkpoint not in assets:
        record = root / checkpoint
        write_json(record, {"commit": draft.commit, "receipts": review["receipts"], "images": images})
        draft.upload(record)
    windows = {name: digest for name, digest in receipts["windows-x64"]["files"].items() if name.endswith(".zip")}
    sums = root / "SHA256SUMS.txt"
    sums.write_text("".join(f"{digest}  {name}\n" for name, digest in sorted(windows.items())), encoding="utf-8")
    release = root / "release-inventory.json"
    write_json(release, {"commit": draft.commit, "version": version, "images": images, "tags": promoted,
                         "windows": windows, "sources": review["source_assets"], "receipts": review["receipts"]})
    for path in (sums, release, write_compose(root, version)):
        if path.name in assets:
            verify_remote(assets[path.name], sha256(path))
        else:
            draft.upload(path)
    for name in sorted(assets):
        if name.startswith("staged-"):
            run("gh", "release", "delete-asset", draft.tag, name, *draft.options, "--yes")
    if any(name.startswith("staged-") for name in draft.assets()):
        raise ValueError("Docker transfer archives must be removed before publication")
    promote_tag("latest", full, rolling=True)
    promote_tag("controller", controller, rolling=True)
    run("gh", "release", "edit", draft.tag, *draft.options, "--draft=false", "--latest")


def write_compose(root, version):
    path = root / "360-export-server-compose.zip"
    config = Path("compose.yaml").read_text(encoding="utf-8").replace(
        "360-export-server:controller", f"0x464e/360-export-server:{version}-controller")
    gpu = Path("deploy/compose.gpu.yaml").read_text(encoding="utf-8").replace(
        "360-export-server:full", f"0x464e/360-export-server:{version}")
    with ZipFile(path, "w") as archive:
        for name, content in {"compose.yaml": config, "deploy/compose.gpu.yaml": gpu,
                              ".env.example": "EXPORT360_INPUT_DIR=/path/to/recordings\n"
                                              "EXPORT360_LIBRARY_PARENT=/path/to/destination\n"}.items():
            archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "stage", "publish"))
    parser.add_argument("tag")
    parser.add_argument("commit")
    parser.add_argument("--target", choices=TARGETS)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--image")
    args = parser.parse_args()
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", args.tag) or not re.fullmatch(r"[a-f0-9]{40}", args.commit):
        parser.error("Expected a release tag and an exact commit SHA")
    draft = Draft(args.tag, args.commit)
    if args.mode == "publish":
        publish(draft, args.directory)
    elif args.target:
        assets = draft.assets()
        exists = f"receipt-{args.target}.json" in assets
        if exists:
            with TemporaryDirectory() as work:
                draft.receipt(args.target, Path(work), assets)
        elif args.mode == "stage":
            stage(draft, args)
        if args.mode == "check":
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
                stream.write(f"ready={'true' if exists else 'false'}\n")


if __name__ == "__main__":
    main()
