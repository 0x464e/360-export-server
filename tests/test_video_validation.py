"""Small spherical video fixture, generated without camera footage or vendor code."""
import shutil
import struct
import subprocess

import pytest

from stitch_server.config import Profile
from stitch_server.media import duration, frame_rate, probe, spherical, streams
from stitch_server.sdk import COLOR_KEYS, coded_digest, exif, repair, stitch_plan, validate_stitched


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


def test_spherical_video_metadata_repair_keeps_encoded_streams(tmp_path):
    if not shutil.which("exiftool"):
        pytest.skip("ExifTool is needed for the synthetic HEVC metadata round trip")
    source = tmp_path / "source.mp4"
    out = tmp_path / "result.mp4"
    args = [
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1920x960:rate=30000/1001",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "1.1",
        "-threads", "1", "-c:v", "libx265", "-preset", "ultrafast", "-x265-params",
        "pools=none:frame-threads=1:log-level=error:colorprim=bt709:transfer=bt709:colormatrix=bt709:range=limited", "-pix_fmt", "yuv420p",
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
    profile = Profile(timezone="Europe/Helsinki")
    report = {
        "width": 1920, "height": 960, "bit_depth": 8, "model": "X5", "fps": str(frame_rate(track)),
        "seconds": duration(track, info), "color": {key: track.get(key) for key in COLOR_KEYS},
        "audio": True, "gps": {"latitude": 10.075, "longitude": -20.125, "timestamp_ms": 1763765957480},
    }
    plan = {"evidence": report, "profile": profile.model_dump(), "render": stitch_plan(report, profile),
            "action": "stitch_video"}
    assert validate_stitched(out, source, plan)["seconds"] > 1
    encoded = coded_digest(out, False)
    repair(out, source, plan)
    result = exif(out, ["QuickTime:CreateDate", "Keys:CreationDate", "Keys:Model", "XMP-GSpherical:ProjectionType",
                        "Keys:GPSCoordinates"])
    assert result["Keys:CreationDate"].startswith("2025:11:22")
    assert result["QuickTime:CreateDate"] == "2025:11:21 22:59:17"
    assert result["Keys:Model"] == "Insta360 X5"
    assert result["XMP-GSpherical:ProjectionType"] == "equirectangular"
    assert "Keys:GPSCoordinates" in result
    assert coded_digest(out, False) == encoded
    assert spherical(probe(out))
