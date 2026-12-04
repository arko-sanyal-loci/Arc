import io

import pytest
from PIL import Image

from core.image_packet import encode_image_packet


def _png() -> bytes:
    image = Image.new("RGB", (800, 400), (20, 80, 130))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_packet_encodes_actual_preview_and_native_detail_without_exif():
    source = _png()
    packet = encode_image_packet(source, [(100, 40, 300, 180)])
    assert packet.width == 800 and packet.height == 400
    assert packet.encoded_bytes == len(packet.preview_webp) + len(packet.crops[0].webp)
    assert packet.byte_ratio == len(source) / packet.encoded_bytes
    with Image.open(io.BytesIO(packet.preview_webp)) as preview:
        assert preview.size == (320, 160)
        assert "exif" not in preview.info
    with Image.open(io.BytesIO(packet.crops[0].webp)) as crop:
        assert crop.size == (200, 140)


def test_bad_roi_and_non_image_are_rejected():
    with pytest.raises(ValueError):
        encode_image_packet(_png(), [(-1, 0, 10, 10)])
    with pytest.raises(ValueError):
        encode_image_packet(b"not an image")
