import hashlib
import os
import re
import shutil
import stat
import unicodedata
from collections.abc import Callable
from pathlib import Path, PurePosixPath, PureWindowsPath

BUFFER = 1024 * 1024
SAMPLE = 64 * 1024
CHUNK = 4 * BUFFER


class StorageError(ValueError):
    pass


def path_key(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


def components(relative: str) -> tuple[str, ...]:
    parts = relative.split("/")
    if not relative or PureWindowsPath(relative).drive or PurePosixPath(relative).is_absolute():
        raise StorageError("Path must be relative")
    for part in parts:
        if (
            part in ("", ".", "..")
            or part.endswith((" ", "."))
            or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
            or PureWindowsPath(part).is_reserved()
        ):
            raise StorageError("Unsafe path component")
    return tuple(parts)


def usable_root(raw: str) -> Path:
    if not raw:
        raise StorageError("Storage path is unconfigured")
    root = Path(raw)
    if not root.is_absolute() or not root.is_dir():
        raise StorageError("Storage path is unavailable")
    return root.resolve(strict=True)


def safe_path(root: Path, relative: str, *, make_parents: bool = False, match_case: bool = True) -> Path:
    path = root
    parts = components(relative)
    for index, part in enumerate(parts):
        if match_case and path.is_dir():
            with os.scandir(path) as entries:
                matches = [entry.name for entry in entries if path_key(entry.name) == path_key(part)]
            if matches and matches != [part]:
                raise StorageError("Case or Unicode path collision")
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            if index < len(parts) - 1 and make_parents:
                path.mkdir(exist_ok=True)
                info = path.lstat()
            else:
                continue
        attributes = getattr(info, "st_file_attributes", 0)
        if stat.S_ISLNK(info.st_mode) or attributes & 0x400:
            raise StorageError("Links and reparse points are forbidden")
        expected = stat.S_ISREG if index == len(parts) - 1 else stat.S_ISDIR
        if not expected(info.st_mode):
            raise StorageError("Unexpected filesystem entry")
    return path


def identity(path: Path) -> dict:
    with path.open("rb") as stream:
        first = os.fstat(stream.fileno())
        digest = hashlib.sha256()
        for offset in sorted({0, max(0, first.st_size // 2 - SAMPLE // 2), max(0, first.st_size - SAMPLE)}):
            stream.seek(offset)
            digest.update(stream.read(SAMPLE))
        last = os.fstat(stream.fileno())
    if (first.st_size, first.st_mtime_ns) != (last.st_size, last.st_mtime_ns):
        raise StorageError("Input changed while reading")
    return {"size": last.st_size, "mtime_ns": last.st_mtime_ns, "fingerprint": digest.hexdigest()}


def same_identity(expected: dict, actual: dict, tolerance_ns: int = 0) -> bool:
    return (
        expected["size"] == actual["size"]
        and expected["fingerprint"] == actual["fingerprint"]
        and abs(expected["mtime_ns"] - actual["mtime_ns"]) <= tolerance_ns
    )


def file_digest(path: Path, tick: Callable[[], None] | None = None) -> str:
    with path.open("rb") as stream:
        if tick is None:
            return hashlib.file_digest(stream, "sha256").hexdigest()
        digest = hashlib.sha256()
        while block := stream.read(BUFFER):
            digest.update(block)
            tick()
        return digest.hexdigest()


def reserve(directory: Path, needed: int) -> None:
    if shutil.disk_usage(directory).free < needed + 16 * BUFFER:
        raise StorageError("Insufficient scratch space")


def sync_dir(directory: Path) -> None:
    if os.name == "posix":
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def copy_verified(source: Path, stage: Path, size: int, digest: str,
                  tick: Callable[[], None] | None = None) -> None:
    reserve(stage.parent, size)
    with source.open("rb") as data, stage.open("xb") as target:
        left = size
        while left and (block := data.read(min(BUFFER, left))):
            target.write(block)
            left -= len(block)
            if tick:
                tick()
        if left or data.read(1):
            raise StorageError("Transferred result changed length")
        target.flush()
        os.fsync(target.fileno())
    if stage.stat().st_size != size or file_digest(stage, tick) != digest:
        raise StorageError("Copied bytes did not match the result")
    sync_dir(stage.parent)


def validate_layout(input_root: Path, output_root: Path, stage_root: Path, shared: Path | None = None) -> None:
    roots = (input_root, output_root, stage_root, shared) if shared else (input_root, output_root, stage_root)
    for index, root in enumerate(roots):
        if any(root == other or root.is_relative_to(other) for other in roots[index + 1:]):
            raise StorageError("Input, library and staging must be disjoint")
        if any(other.is_relative_to(root) for other in roots[index + 1:]):
            raise StorageError("Input, library and staging must be disjoint")
    if output_root.stat().st_dev != stage_root.stat().st_dev:
        raise StorageError("Library and staging must be on the same filesystem")


def file_key(path: Path) -> str:
    info = path.stat()
    if not info.st_ino:
        raise StorageError("Filesystem does not expose a stable file identity")
    return f"{info.st_dev}:{info.st_ino}"


def root_key(path: Path, marker: str) -> str:
    if not marker:
        return file_key(path)
    label = safe_path(path, ".stitch-root", match_case=False)
    with label.open("rb") as stream:
        measured = stream.read(96).strip()
    if measured != marker.encode("ascii"):
        raise StorageError("Configured input marker is missing or different")
    return "marker:" + hashlib.sha256(measured).hexdigest()
