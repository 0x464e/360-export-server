import math
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from export_server.catalog import PROBE_VERSION
from export_server.config import Profile
from export_server.media import (
    MediaError,
    decode,
    duration,
    frame_rate,
    invoke,
    media_tool,
    probe,
    spherical,
    streams,
)

SDK_VERSION = "3.2.0"
PHOTO_SIZES = {"X5": (11904, 5952), "X6": (15520, 7760)}
COLOR_KEYS = ("color_range", "color_space", "color_primaries", "color_transfer")


class GPS(BaseModel):
    timestamp_ms: int
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class VendorEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocol: int
    sdk: str = Field(max_length=32)
    media_ok: bool
    metadata_ok: bool
    mode: int
    width: int = Field(ge=0, le=32768)
    height: int = Field(ge=0, le=32768)
    model: str = Field(max_length=100)
    gyro: bool
    gps_status: str = Field(max_length=32)
    gps: GPS | None = None


def exif(path: Path, keys: list[str]) -> dict:
    result = invoke([media_tool("exiftool"), "-json", "-n", "-G1", *[f"-{key}" for key in keys], str(path)])
    return result[0]


def parse_wall(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value[:10].replace(":", "-") + value[10:])
    except ValueError:
        return None


def capture_info(tags: dict, photo: bool, timezone: str | None = None, shift_minutes: int = 0) -> dict:
    wall = parse_wall(tags.get("ExifIFD:DateTimeOriginal" if photo else "Keys:CreationDate"))
    movie = parse_wall(tags.get("QuickTime:CreateDate"))
    utc = movie.replace(tzinfo=UTC) if movie and movie.year > 1970 and not photo else None
    provenance = "quicktime_utc" if utc else "unknown"
    if photo and wall and not wall.tzinfo:
        offset = tags.get("ExifIFD:OffsetTimeOriginal")
        if isinstance(offset, str) and re.fullmatch(r"[+-]\d\d:\d\d", offset):
            wall = parse_wall(wall.isoformat() + offset) or wall
    if wall and wall.tzinfo:
        if utc is None:
            utc = wall.astimezone(UTC)
            provenance = "embedded_offset"
        elif abs((wall.astimezone(UTC) - utc).total_seconds()) > 2:
            wall = None
    if shift_minutes:
        delta = timedelta(minutes=shift_minutes)
        utc = utc + delta if utc else None
        wall = wall + delta if wall else None
        provenance = "user_clock_shift"
    if timezone:
        zone = ZoneInfo(timezone)
        if utc:
            wall = utc.astimezone(zone)
        elif wall:
            naive = wall.replace(tzinfo=None)
            early = naive.replace(tzinfo=zone, fold=0)
            late = naive.replace(tzinfo=zone, fold=1)
            if early.utcoffset() == late.utcoffset() and early.astimezone(UTC).astimezone(zone) == early:
                utc = early.astimezone(UTC)
                wall = early
                if not shift_minutes:
                    provenance = "user_timezone"
    return {"utc": utc.isoformat() if utc else None,
            "wall": wall.replace(tzinfo=None).isoformat() if wall else None,
            "offset": wall.strftime("%z") if wall and wall.tzinfo else None,
            "provenance": provenance}


def tags_for_source(path: Path) -> dict:
    return exif(path, [
        "IFD0:Make", "Model", "DateTimeOriginal", "OffsetTimeOriginal", "QuickTime:CreateDate", "Keys:CreationDate",
    ])


def camera_name(value: str) -> str | None:
    match = re.fullmatch(r"(?:Insta360\s*)?(X[56])", value.strip(), re.I)
    return match[1].upper() if match else None


def classify(kind: str, vendor: VendorEvidence, info: dict, tags: dict) -> tuple[str, str, dict]:
    model = camera_name(vendor.model)
    evidence = {"probe_version": PROBE_VERSION, "sdk": vendor.sdk, "mode": vendor.mode, "model": model,
                "gyro": vendor.gyro, "gps_status": vendor.gps_status, "gps": None}
    timing = capture_info(tags, kind == "insp")
    evidence["capture"] = timing
    if vendor.protocol != 1 or vendor.sdk != SDK_VERSION:
        return "review", "SDK version has no verified classification policy", evidence
    if not vendor.media_ok or not vendor.metadata_ok:
        return "review", "SDK could not parse media or camera metadata", evidence
    if kind == "insv" and vendor.mode in {1, 2, 20}:
        reasons = {1: "Bullet Time requires a manual flat export", 2: "Timelapse playback timing needs review",
                   20: "PureVideo requires manual review"}
        return "review", reasons[vendor.mode], evidence
    video = streams(info, "video")
    if kind == "insp":
        model_tag = camera_name(str(tags.get("IFD0:Model", "")))
        size = (video[0].get("width"), video[0].get("height")) if len(video) == 1 else None
        if size and model and model_tag == model and vendor.mode in {0, 3} and vendor.gyro and (
            size == PHOTO_SIZES[model] and video[0].get("codec_name") == "mjpeg"
        ):
            return "sphere_photo", "Verified X5/X6 panorama photo source", {
                **evidence, "width": size[0], "height": size[1],
            }
        return "review", "Photo mode, model or JPEG payload needs review", evidence
    if not model or vendor.mode != 0 or not vendor.gyro or len(video) != 2 or spherical(info):
        return "review", "Video mode, camera identity or lens layout needs review", evidence
    first, second = video
    if not all(
        v.get("codec_name") == "hevc" and v.get("width") == v.get("height") and v.get("width", 0) > 0
        and v.get("width") == first.get("width") and v.get("profile") == first.get("profile")
        and all(v.get(key) == first.get(key) for key in COLOR_KEYS) for v in video
    ):
        return "review", "Dual-lens track geometry or codec needs review", evidence
    if first.get("profile") not in {"Main", "Main 10"} or not all(
        first.get(key) == "bt709" for key in COLOR_KEYS[1:]
    ) or first.get("color_range") not in {"pc", "tv"}:
        return "review", "Color or bit depth needs review", evidence
    rate = frame_rate(first)
    length = duration(first, info)
    if rate != frame_rate(second) or abs(length - duration(second, info)) > 1 / float(rate):
        return "review", "Lens timing differs across tracks", evidence
    if vendor.width != 2 * vendor.height or vendor.width < 1920:
        return "review", "SDK panorama size is unavailable", evidence
    rates = []
    for track in video:
        value = str(track.get("bit_rate", ""))
        rates.append(int(value) if value.isdigit() else 0)
    frames = str(first.get("nb_frames", ""))
    evidence.update(width=vendor.width, height=vendor.height, fps=str(rate), seconds=length, track_bps=rates,
                    frames=int(frames) if frames.isdigit() else None,
                    bit_depth=10 if first.get("profile") == "Main 10" else 8,
                    color={key: first.get(key) for key in COLOR_KEYS}, audio=bool(streams(info, "audio")))
    if vendor.gps and timing["utc"]:
        offset = vendor.gps.timestamp_ms / 1000 - datetime.fromisoformat(timing["utc"]).timestamp()
        if 0 <= offset <= length:
            evidence["gps_status"] = "late" if offset > 5 else "in_clip"
            if offset <= 5:
                evidence["gps"] = vendor.gps.model_dump()
    if rate > 50:
        return "review", "Ordinary high-frame-rate video requires playback timing verification", evidence
    return "sphere_video", "Verified ordinary SDR dual-lens video", evidence


def stitch_plan(evidence: dict, profile: Profile) -> dict:
    native = evidence["width"]
    width = min(native, profile.width_cap or native) // 4 * 4
    track_rates = evidence.get("track_bps", [])
    bitrate = 0
    if track_rates:
        if profile.bitrate_mode == "target":
            bitrate = round(profile.target_mbps * 1_000_000)
        elif profile.bitrate_mode == "combined":
            if not all(track_rates):
                raise MediaError("Combined video rate unavailable")
            bitrate = round(sum(track_rates) * profile.fraction)
        if profile.max_mbps:
            maximum = round(profile.max_mbps * 1_000_000)
            if (bitrate or track_rates[0]) > maximum or not track_rates[0]:
                bitrate = min(bitrate or maximum, maximum)
    expected = bitrate or (track_rates[0] if track_rates else 0)
    return {"width": width, "height": width // 2, "bitrate": bitrate, "estimated_bps": expected,
            "estimated_bytes": round(expected * evidence.get("seconds", 0) / 8) or None}


def check_picture(path: Path, seconds: float = 0) -> None:
    seek = ["-ss", str(seconds / 2)] if seconds else []
    args = [media_tool("ffmpeg"), "-nostdin", "-v", "error", "-protocol_whitelist", "file", *seek,
            "-threads", "2", "-i", str(path), "-frames:v", "1",
            "-vf", "scale=32:16,format=gray", "-threads", "1", "-f", "rawvideo", "pipe:1"]
    try:
        payload = subprocess.check_output(args, timeout=60, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaError("Panorama sample failed to decode") from exc
    if len(payload) != 512 or max(payload) <= 16:
        raise MediaError("Panorama sample is blank or missing")


def validate_stitched(path: Path, source: Path, plan: dict) -> dict:
    info = probe(path)
    video = streams(info, "video")
    expected = plan["render"]
    evidence = plan["evidence"]
    if len(video) != 1 or (video[0].get("width"), video[0].get("height")) != (
        expected["width"], expected["height"]
    ):
        raise MediaError("Unexpected panorama dimensions or stream count")
    stream = video[0]
    photo = plan["action"] == "stitch_photo"
    seconds = 0.0
    if photo:
        if stream.get("codec_name") != "mjpeg" or streams(info, "audio"):
            raise MediaError("Expected one panorama JPEG")
    else:
        if stream.get("codec_name") != "hevc" or not spherical(info):
            raise MediaError("Expected spherical HEVC")
        if stream.get("profile") != ("Main 10" if evidence["bit_depth"] == 10 else "Main") or any(
            stream.get(key) != value for key, value in evidence["color"].items()
        ):
            raise MediaError("Bit depth or color tags changed")
        seconds = duration(stream, info)
        fps = frame_rate(stream)
        if str(fps) != evidence["fps"] or abs(seconds - evidence["seconds"]) > 1.1 / float(fps):
            raise MediaError("Unexpected frame rate or duration")
        frames = str(stream.get("nb_frames", ""))
        if evidence.get("frames") and (not frames.isdigit() or abs(int(frames) - evidence["frames"]) > 1):
            raise MediaError("Unexpected panorama frame count")
        try:
            if abs(float(stream.get("start_time", 0))) > 1 / float(fps):
                raise MediaError("Unexpected panorama start timestamp")
        except (ValueError, TypeError) as exc:
            raise MediaError("Panorama timing could not be verified") from exc
        audio = streams(info, "audio")
        original_audio = streams(probe(source), "audio")
        if len(audio) != len(original_audio) or len(audio) > 1:
            raise MediaError("Unexpected audio stream count")
        if audio and (audio[0].get("codec_name") != "aac" or (audio[0].get("sample_rate"), audio[0].get("channels"))
                      != (original_audio[0].get("sample_rate"), original_audio[0].get("channels")) or
                      abs(duration(audio[0], info) - seconds) > max(0.05, 2 / float(fps))):
            raise MediaError("Unexpected audio layout or timing")
    check_picture(path, seconds)
    decode(path, seconds, plan["profile"]["full_decode"])
    rate = str(stream.get("bit_rate", ""))
    size = path.stat().st_size
    return {"seconds": seconds, "bytes": size, "actual_bps": int(rate) if seconds and rate.isdigit() else None,
            "total_bps": round(8 * size / seconds) if seconds else None}


def coded_digest(path: Path, photo: bool) -> str:
    if photo:
        import hashlib

        digest = hashlib.sha256()
        with path.open("rb") as stream:
            if stream.read(2) != b"\xff\xd8":
                raise MediaError("Expected a JPEG codestream")
            for _ in range(4096):
                marker = stream.read(2)
                if marker == b"\xff\xda":
                    while block := stream.read(1024 * 1024):
                        digest.update(block)
                    return digest.hexdigest()
                if len(marker) != 2 or marker[0] != 255:
                    break
                size_raw = stream.read(2)
                size = int.from_bytes(size_raw, "big")
                if size < 2:
                    break
                payload = stream.read(size - 2)
                if not 0xE0 <= marker[1] <= 0xEF and marker[1] != 0xFE:
                    digest.update(marker + size_raw + payload)
        raise MediaError("Invalid JPEG codestream")
    args = [media_tool("ffmpeg"), "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-i", str(path),
            "-map", "0:v", "-map", "0:a?", "-c", "copy", "-f", "streamhash", "-hash", "sha256", "-"]
    try:
        return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=1200).decode().strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaError("Could not verify encoded stream identity") from exc


def repair(path: Path, source: Path, plan: dict) -> None:
    photo = plan["action"] == "stitch_photo"
    width, height = (plan["render"][key] for key in ("width", "height"))
    profile = Profile.model_validate(plan["profile"])
    source_tags = tags_for_source(source)
    timing = capture_info(source_tags, photo, profile.timezone, profile.clock_shift_minutes)
    model = "Insta360 " + plan["evidence"]["model"]
    fields: dict[str, str | int] = {}
    gps = plan["evidence"].get("gps")
    if photo:
        source_make = source_tags.get("IFD0:Make")
        make = source_make if source_make in ("Arashi Vision", "Insta360") else "Insta360"
        fields = {
            "IFD0:Make": make, "IFD0:Model": model, "XMP-GPano:ProjectionType": "equirectangular",
            "XMP-GPano:UsePanoramaViewer": "True", "XMP-GPano:FullPanoWidthPixels": width,
            "XMP-GPano:FullPanoHeightPixels": height, "XMP-GPano:CroppedAreaImageWidthPixels": width,
            "XMP-GPano:CroppedAreaImageHeightPixels": height, "XMP-GPano:CroppedAreaLeftPixels": 0,
            "XMP-GPano:CroppedAreaTopPixels": 0,
        }
        if timing["wall"]:
            fields["ExifIFD:DateTimeOriginal"] = datetime.fromisoformat(timing["wall"]).strftime("%Y:%m:%d %H:%M:%S")
        if timing["offset"]:
            offset = timing["offset"]
            fields["ExifIFD:OffsetTimeOriginal"] = offset[:3] + ":" + offset[3:]
    else:
        fields = {"Keys:Make": "Insta360", "Keys:Model": model}
        if timing["utc"]:
            utc = datetime.fromisoformat(timing["utc"]).astimezone(UTC)
            fields["QuickTime:CreateDate"] = utc.strftime("%Y:%m:%d %H:%M:%S")
            wall = datetime.fromisoformat(timing["wall"]) if timing["wall"] else utc
            tz = timing["offset"] or "+0000"
            fields["Keys:CreationDate"] = wall.strftime("%Y:%m:%d %H:%M:%S") + tz[:3] + ":" + tz[3:]
        if gps:
            fields["Keys:GPSCoordinates#"] = f'{gps["latitude"]:+.7f}{gps["longitude"]:+.7f}/'
    projection_tags = [] if photo else ["XMP-GSpherical:ProjectionType"]
    projection = exif(path, projection_tags) if projection_tags else {}
    before = coded_digest(path, photo)
    try:
        subprocess.run([media_tool("exiftool"), "-overwrite_original", *[f"-{key}={value}" for key, value in fields.items()],
                        str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaError("Metadata repair failed") from exc
    observed = exif(path, [key.rstrip("#") for key in fields])
    for key, value in fields.items():
        actual = observed.get(key.rstrip("#"))
        if key == "XMP-GPano:UsePanoramaViewer":
            valid = str(actual).lower() in {"true", "1"}
        elif key == "Keys:GPSCoordinates#":
            try:
                lat, lon, *_ = str(actual).split()
                valid = (math.isclose(float(lat), gps["latitude"], abs_tol=0.000002) and
                         math.isclose(float(lon), gps["longitude"], abs_tol=0.000002))
            except (TypeError, ValueError):
                valid = False
        else:
            valid = str(actual) == str(value)
        if not valid:
            raise MediaError("Repaired metadata failed readback")
    projection_after = exif(path, projection_tags) if projection_tags else {}
    if (before != coded_digest(path, photo) or (not photo and not spherical(probe(path)))
            or projection.get("XMP-GSpherical:ProjectionType") != projection_after.get("XMP-GSpherical:ProjectionType")):
        raise MediaError("Encoded media or spherical projection changed during metadata repair")
