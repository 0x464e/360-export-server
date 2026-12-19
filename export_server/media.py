import json
import math
import os
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any


class MediaError(ValueError):
    pass


def media_tool(name: str) -> str:
    directory = os.environ.get("EXPORT360_MEDIA_BIN")
    if directory:
        return str(Path(directory) / (name + (".exe" if os.name == "nt" else "")))
    return name


def media_tools() -> dict[str, bool]:
    return {name: shutil.which(media_tool(name)) is not None for name in ("ffmpeg", "ffprobe", "exiftool")}


def invoke(arguments: list[str], timeout: int = 45) -> Any:
    try:
        with tempfile.TemporaryFile() as output:
            result = subprocess.run(arguments, stdout=output, stderr=subprocess.DEVNULL, timeout=timeout)
            if result.returncode or output.tell() > 2 * 1024**2:
                raise MediaError("Media tools rejected the file")
            output.seek(0)
            return json.load(output)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise MediaError("Media probe failed or exceeded its limit") from exc


def probe(path: Path) -> dict:
    return invoke([
        media_tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file", "-show_format", "-show_streams",
        "-of", "json", str(path),
    ])


def streams(info: dict, kind: str) -> list[dict]:
    return [stream for stream in info.get("streams", []) if stream.get("codec_type") == kind]


def duration(stream: dict, info: dict) -> float:
    try:
        seconds = float(stream.get("duration") or info.get("format", {}).get("duration"))
        if math.isfinite(seconds) and seconds > 0:
            return seconds
    except (ValueError, TypeError):
        pass
    raise MediaError("Media has no valid duration")


def frame_rate(stream: dict) -> Fraction:
    try:
        rate = Fraction(stream["avg_frame_rate"])
        if 0 < rate <= 1000:
            return rate
    except (KeyError, ValueError, ZeroDivisionError, TypeError):
        pass
    raise MediaError("Media has no valid frame rate")


def spherical(info: dict) -> bool:
    return any(
        side.get("projection") == "equirectangular" for stream in streams(info, "video")
        for side in stream.get("side_data_list", [])
    )


def decode(path: Path, seconds: float = 0, full: bool = False) -> None:
    base = [media_tool("ffmpeg"), "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file", "-threads", "2"]
    for position in ([0] if full or not seconds else [0, seconds / 2, max(0, seconds - min(0.5, seconds / 4))]):
        seek = ["-ss", str(position)] if position > 0 else []
        args = base + seek + ["-i", str(path), "-map", "0:v:0", "-map", "0:a?"]
        if not full:
            args += ["-frames:v", "1"]
        try:
            subprocess.run(
                args + ["-f", "null", "-"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=True, timeout=3600 if full else 90,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise MediaError("Media failed decode validation") from exc


def validate_flat(path: Path, full: bool = False) -> dict:
    info = probe(path)
    video = streams(info, "video")
    formats = info.get("format", {}).get("format_name", "").split(",")
    if len(video) != 1 or "mp4" not in formats or spherical(info):
        raise MediaError("Expected a flat MP4 with one video track")
    if video[0].get("disposition", {}).get("attached_pic") or not video[0].get("width"):
        raise MediaError("Expected a playable video track")
    seconds = duration(video[0], info)
    rate = frame_rate(video[0])
    decode(path, seconds, full)
    return {
        "width": video[0]["width"], "height": video[0]["height"], "fps": str(rate),
        "seconds": seconds, "codec": video[0]["codec_name"], "projection": "flat",
    }
