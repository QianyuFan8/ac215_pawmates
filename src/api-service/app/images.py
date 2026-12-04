"""Photo processing: validate an upload, read when it was taken, and re-encode it so nothing private is stored.

Every photo is re-encoded as a JPEG without metadata. Phone photos carry EXIF, often including GPS
coordinates of the caregiver's home; the capture time is the one field worth keeping, so it is read first
and stored as a column (image_files.captured_at), then the rest is dropped with the original bytes.
Gemini never sees these images: photos are evidence attached to a note, the note's text drives extraction.
"""
import io
from dataclasses import dataclass
from datetime import datetime

from PIL import Image, ImageOps, UnidentifiedImageError

from . import config

MAX_BYTES = 10 * 1024 * 1024           # per upload; nginx allows 25 MB for the whole request
MAX_PER_MESSAGE = 4
ALLOWED = {"JPEG", "PNG", "WEBP", "MPO"}  # MPO: the multi-picture JPEG some phones produce
FULL_EDGE, THUMB_EDGE = 2048, 400
PROFILE_EDGE, PROFILE_THUMB = 512, 128
EXIF_DATETIME_ORIGINAL, EXIF_DATETIME, EXIF_IFD = 0x9003, 0x0132, 0x8769
Image.MAX_IMAGE_PIXELS = 60_000_000    # refuse decompression bombs well before they exhaust memory


class PhotoError(ValueError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


@dataclass
class Processed:
    full: bytes
    thumb: bytes
    width: int
    height: int
    captured_at: datetime | None


def captured_at(img: Image.Image) -> datetime | None:
    """EXIF DateTimeOriginal (else DateTime) as an aware datetime in the app's timezone; cameras record
    local wall-clock time with no zone, and the caregiver's zone is the best guess for it."""
    try:
        exif = img.getexif()
        raw = exif.get_ifd(EXIF_IFD).get(EXIF_DATETIME_ORIGINAL) or exif.get(EXIF_DATETIME)
        if not raw:
            return None
        return datetime.strptime(str(raw).strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S").replace(tzinfo=config.TZ)
    except Exception:     # malformed EXIF is common and never a reason to refuse the photo
        return None


def _jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85, optimize=True, progressive=True)   # no exif= argument: metadata is dropped
    return buf.getvalue()


def _open(data: bytes) -> Image.Image:
    if not data:
        raise PhotoError(422, "empty file")
    if len(data) > MAX_BYTES:
        raise PhotoError(413, f"photo is larger than {MAX_BYTES // (1024 * 1024)} MB")
    try:
        probe = Image.open(io.BytesIO(data))
        fmt = probe.format
        probe.verify()                                   # structural check; the image must be reopened after it
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        raise PhotoError(415, "not a readable image (use JPEG, PNG or WebP)")
    if fmt not in ALLOWED:
        raise PhotoError(415, f"{fmt} images are not supported (use JPEG, PNG or WebP)")
    return img


def _rgb(img: Image.Image) -> Image.Image:
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))   # transparent PNGs onto white, as a viewer expects
        bg.paste(img, mask=img.getchannel("A"))
        return bg
    return img.convert("RGB")


def process(data: bytes) -> Processed:
    """An observation photo: long edge at most 2048 px, plus a 400 px thumbnail."""
    img = _open(data)
    when = captured_at(img)
    img = _rgb(ImageOps.exif_transpose(img))             # turn it upright before the orientation tag is dropped
    img.thumbnail((FULL_EDGE, FULL_EDGE))
    thumb = img.copy()
    thumb.thumbnail((THUMB_EDGE, THUMB_EDGE))
    return Processed(_jpeg(img), _jpeg(thumb), img.width, img.height, when)


def process_profile(data: bytes) -> Processed:
    """A pet's profile photo: centre-cropped square, 512 px, plus a 128 px thumbnail for small avatars."""
    img = _open(data)
    when = captured_at(img)
    img = ImageOps.fit(_rgb(ImageOps.exif_transpose(img)), (PROFILE_EDGE, PROFILE_EDGE))
    thumb = img.resize((PROFILE_THUMB, PROFILE_THUMB), Image.LANCZOS)
    return Processed(_jpeg(img), _jpeg(thumb), img.width, img.height, when)
