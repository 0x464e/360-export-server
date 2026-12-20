import shutil

import pytest
from media_checks import verify_panorama_jpeg, verify_spherical_video

pytestmark = pytest.mark.skipif(not shutil.which("exiftool"), reason="Metadata round trips require ExifTool")


@pytest.mark.parametrize("depth", [8, 10])
def test_spherical_video_metadata_repair_keeps_encoded_streams(tmp_path, depth):
    verify_spherical_video(tmp_path, depth)


def test_panorama_jpeg_metadata_repair_keeps_encoded_image(tmp_path):
    verify_panorama_jpeg(tmp_path)
