"""Profile images: checked, squared, shrunk and re-encoded before they're stored."""

import io

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.exceptions.app_error import AppError

MAX_IMAGE_BYTES = 5 * 1024 * 1024
AVATAR_SIZE = 256  # pixels, square
_FORMATS = {"JPEG", "PNG", "WEBP"}
_MAX_PIXELS = 40_000_000  # a larger picture is refused before it's decoded


def avatar_webp(data: bytes) -> bytes:
    """The uploaded image as a 256x256 WebP: turned upright, cropped to its centre square.
    Re-encoding drops everything but the pixels (location and camera data included)."""
    if len(data) > MAX_IMAGE_BYTES:
        raise AppError(422, "The image is too large: up to 5 MB.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in _FORMATS:
                raise AppError(422, "Use a JPEG, PNG or WebP image.")
            if image.width * image.height > _MAX_PIXELS:
                raise AppError(422, "The image is too large: up to 40 megapixels.")
            upright = ImageOps.exif_transpose(image)
            mode = "RGBA" if "A" in upright.getbands() else "RGB"
            square = ImageOps.fit(
                upright.convert(mode), (AVATAR_SIZE, AVATAR_SIZE), Image.Resampling.LANCZOS
            )
            out = io.BytesIO()
            square.save(out, "WEBP", quality=85)
            return out.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise AppError(422, "That file isn't an image we can read.") from error
