"""Synthetic media round trips shared by source tests and the image smoke test."""

import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from export_server.config import Profile
from export_server.media import duration, frame_rate, probe, spherical, streams
from export_server.sdk import COLOR_KEYS, coded_digest, exif, repair, stitch_plan, validate_stitched


def box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def spherical_boxes(data: bytes, parent: bytes = b"") -> bytes:
    """Append SV3D to the first synthetic video sample entry.

    The fixture's moov follows mdat, so existing sample offsets stay valid.
    Box layout: https://github.com/google/spatial-media/blob/master/docs/spherical-video-v2-rfc.md
    """
    prefix = 8 if parent == b"stsd" else 0
    output = [data[:prefix]]
    cursor = prefix
    while cursor < len(data):
        size, kind = struct.unpack_from(">I4s", data, cursor)
        assert 8 <= size <= len(data) - cursor
        payload = data[cursor + 8:cursor + size]
        if kind in {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stsd"}:
            payload = spherical_boxes(payload, kind)
        if parent == b"stsd" and kind in {b"hvc1", b"hev1"}:
            pose = box(b"prhd", bytes(16))
            projection = box(b"equi", bytes(20))
            header = box(b"svhd", bytes(4) + b"synthetic fixture\x00")
            payload += box(b"sv3d", header + box(b"proj", pose + projection))
        output.append(box(kind, payload))
        cursor += size
    return b"".join(output)


def verify_spherical_video(tmp_path: Path, depth: int) -> None:
    source = tmp_path / "source.mp4"
    out = tmp_path / "result.mp4"
    # Set frame color properties so the encoder and MP4 header carry the same BT.709 values.
    args = [
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=384x192:rate=30000/1001",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "1.1",
        "-threads", "1", "-c:v", "libx265", "-preset", "ultrafast", "-x265-params",
        "pools=none:frame-threads=1:log-level=error",
        "-pix_fmt", "yuv420p10le" if depth == 10 else "yuv420p",
        "-vf", "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-movflags", "+write_colr", "-c:a", "aac", "-metadata", "creation_time=2025-11-21T22:59:17Z", str(source),
    ]
    subprocess.run(args, check=True, stderr=subprocess.DEVNULL)
    out.write_bytes(spherical_boxes(source.read_bytes()))
    assert spherical(probe(out))
    subprocess.run(["exiftool", "-overwrite_original", "-XMP-GSpherical:ProjectionType=equirectangular", str(out)],
                   check=True, stdout=subprocess.DEVNULL)
    info = probe(source)
    track = streams(info, "video")[0]
    assert str(frame_rate(track)) == "30000/1001"
    assert int(track["nb_frames"]) == 33
    audio, = streams(info, "audio")
    assert (audio["codec_name"], audio["channels"], audio["sample_rate"]) == ("aac", 1, "48000")
    color = {"color_range": "tv", "color_space": "bt709", "color_primaries": "bt709", "color_transfer": "bt709"}
    assert set(COLOR_KEYS) == color.keys()
    assert {key: track[key] for key in color} == color
    profile = Profile(timezone="Europe/Helsinki")
    report = {
        "width": 384, "height": 192, "bit_depth": depth, "model": "X5", "fps": "30000/1001",
        "seconds": duration(track, info), "frames": 33, "color": color,
        "audio": True, "gps": {"latitude": 10.075, "longitude": -20.125, "timestamp_ms": 1763765957480},
    }
    plan = {"evidence": report, "profile": profile.model_dump(), "render": stitch_plan(report, profile),
            "action": "stitch_video"}
    assert validate_stitched(out, source, plan)["seconds"] > 1
    encoded = coded_digest(out, False)
    repair(out, source, plan)
    plan["profile"]["full_decode"] = True
    validate_stitched(out, source, plan)
    repaired = streams(probe(out), "video")[0]
    assert int(repaired["nb_frames"]) == 33
    result = exif(out, ["QuickTime:CreateDate", "Keys:CreationDate", "Keys:Model", "XMP-GSpherical:ProjectionType",
                        "Keys:GPSCoordinates"])
    assert result["Keys:CreationDate"] == "2025:11:22 00:59:17+02:00"
    assert result["QuickTime:CreateDate"] == "2025:11:21 22:59:17"
    assert result["Keys:Model"] == "Insta360 X5"
    assert result["XMP-GSpherical:ProjectionType"] == "equirectangular"
    assert tuple(map(float, result["Keys:GPSCoordinates"].split()[:2])) == (10.075, -20.125)
    assert coded_digest(out, False) == encoded
    assert spherical(probe(out))


def verify_panorama_jpeg(tmp_path: Path) -> None:
    source = tmp_path / "source.jpg"
    out = tmp_path / "result.jpg"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=512x256:rate=1",
        "-frames:v", "1", "-threads", "1", "-c:v", "mjpeg", str(source),
    ], check=True)
    out.write_bytes(source.read_bytes())
    subprocess.run([
        "exiftool", "-overwrite_original", "-IFD0:Make=Arashi Vision",
        "-ExifIFD:DateTimeOriginal=2025:11:21 22:59:17", "-ExifIFD:OffsetTimeOriginal=+00:00", str(source),
    ], check=True, stdout=subprocess.DEVNULL)
    plan = {
        "action": "stitch_photo", "evidence": {"model": "X6"}, "render": {"width": 512, "height": 256},
        "profile": Profile(full_decode=True, timezone="Europe/Helsinki").model_dump(),
    }
    encoded = coded_digest(out, True)
    repair(out, source, plan)
    validate_stitched(out, source, plan)
    tags = exif(out, ["XMP-GPano:ProjectionType", "XMP-GPano:FullPanoWidthPixels",
                      "ExifIFD:DateTimeOriginal", "ExifIFD:OffsetTimeOriginal", "IFD0:Make"])
    assert tags == {
        "SourceFile": str(out), "XMP-GPano:ProjectionType": "equirectangular", "XMP-GPano:FullPanoWidthPixels": 512,
        "ExifIFD:DateTimeOriginal": "2025:11:22 00:59:17", "ExifIFD:OffsetTimeOriginal": "+02:00",
        "IFD0:Make": "Arashi Vision",
    }
    assert coded_digest(out, True) == encoded


if __name__ == "__main__":
    for depth in (8, 10):
        with TemporaryDirectory() as directory:
            verify_spherical_video(Path(directory), depth)
        print(f"{depth}-bit HEVC/AAC metadata repair and full decode verified")
    with TemporaryDirectory() as directory:
        verify_panorama_jpeg(Path(directory))
    print("Spherical JPEG metadata repair and full decode verified")
