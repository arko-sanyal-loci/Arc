"""LOCI-inspired preview and native-detail crop packet for local images.

The vision-hearing and Garena work motivates ROI selection, but this module
uses Pillow's WebP encoder and reports actual encoded byte counts. It does not
copy unlicensed reference code or claim their synthetic CER as byte savings.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from typing import Iterable

from PIL import Image, ImageOps, UnidentifiedImageError


MAX_SOURCE_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 24_000_000
MAX_ROIS = 6
PREVIEW_SIZE = (320, 180)
DETAIL_MAX_SIDE = 512


@dataclass(frozen=True)
class EncodedCrop:
    source_box: tuple[int, int, int, int]
    webp: bytes


@dataclass(frozen=True)
class ImagePacket:
    original_sha256: str
    width: int
    height: int
    preview_webp: bytes
    crops: tuple[EncodedCrop, ...]
    original_bytes: int
    encoded_bytes: int

    @property
    def byte_ratio(self) -> float:
        """Source byte count / packet byte count; may be below one."""
        return self.original_bytes / self.encoded_bytes


def _webp(image: Image.Image, *, quality: int) -> bytes:
    stream = io.BytesIO()
    image.save(stream, format="WEBP", quality=quality, method=4)
    return stream.getvalue()


def encode_image_packet(source: bytes,
                        roi_boxes: Iterable[tuple[int, int, int, int]] = ()) -> ImagePacket:
    """Encode a small overview plus up to six caller-selected detail regions.

    ROI boxes are `(left, top, right, bottom)` in the orientation-corrected
    source image. Callers may supply face/text regions from an approved local
    detector; this encoder does not detect or identify a person itself.
    """
    if not isinstance(source, bytes) or not 0 < len(source) <= MAX_SOURCE_BYTES:
        raise ValueError("image source is empty or too large")
    try:
        with Image.open(io.BytesIO(source)) as opened:
            if opened.format not in {"JPEG", "PNG"} or opened.width * opened.height > MAX_PIXELS:
                raise ValueError("unsupported or oversized image")
            opened.load()
            image = ImageOps.exif_transpose(opened).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("invalid image") from exc
    preview = image.copy()
    preview.thumbnail(PREVIEW_SIZE, Image.Resampling.LANCZOS)
    preview_webp = _webp(preview, quality=72)
    crops: list[EncodedCrop] = []
    for box in roi_boxes:
        if len(crops) >= MAX_ROIS:
            break
        if (not isinstance(box, tuple) or len(box) != 4 or
                not all(isinstance(value, int) for value in box)):
            raise ValueError("ROI must be a four-integer box")
        left, top, right, bottom = box
        if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
            raise ValueError("ROI is outside the image")
        crop = image.crop(box)
        crop.thumbnail((DETAIL_MAX_SIDE, DETAIL_MAX_SIDE), Image.Resampling.LANCZOS)
        crops.append(EncodedCrop(box, _webp(crop, quality=88)))
    encoded = len(preview_webp) + sum(len(item.webp) for item in crops)
    return ImagePacket(hashlib.sha256(source).hexdigest(), image.width, image.height,
                       preview_webp, tuple(crops), len(source), encoded)
