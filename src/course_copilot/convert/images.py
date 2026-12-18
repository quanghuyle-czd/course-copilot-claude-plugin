"""Pictures kept in media/ are PNG or JPG, which every browser, forge and image reader shows.

A PNG or JPG is kept byte for byte: a JPG taken from a PDF is already lossy, and as PNG it would only grow.
So is an animated GIF: as a PNG it would keep only its first frame, and a web page's pictures are kept nowhere
else. Anything else (JPEG 2000, a GIF of one frame, TIFF, BMP, WebP) is converted to PNG, which loses nothing.
Never to JPG on the way in.
"""

import io
import posixpath

VIEWABLE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif")
_PNG = b"\x89PNG\r\n\x1a\n"
_JPG = b"\xff\xd8\xff"
_GIF = (b"GIF87a", b"GIF89a")
# Modes a PNG holds as they are; any other is turned into RGB, or RGBA where it has transparency.
_PNG_MODES = {"1", "L", "LA", "P", "RGB", "RGBA", "I;16"}


def is_animated(data: bytes) -> bool:
    """Whether a GIF has more than one frame."""
    if not data.startswith(_GIF):
        return False
    try:
        from PIL import Image

        return getattr(Image.open(io.BytesIO(data)), "n_frames", 1) > 1
    except Exception:
        return False


def kind(data: bytes) -> str | None:
    """'png', 'jpg' or 'gif' (an animated one) for a picture kept as it is, by its bytes; None for anything else."""
    if data.startswith(_PNG):
        return "png"
    if data.startswith(_JPG):
        return "jpg"
    if is_animated(data):
        return "gif"
    return None


def is_viewable(name: str, data: bytes | None = None) -> bool:
    """Whether a picture is kept as it is: a PNG or JPG, or an animated GIF, named as one.

    Without its bytes, a .gif cannot be told animated or not, and does not count.
    """
    suffix = posixpath.splitext(name)[1].lower()
    if suffix not in VIEWABLE_SUFFIXES or (suffix == ".gif" and data is None):
        return False
    return data is None or kind(data) == {".png": "png", ".gif": "gif"}.get(suffix, "jpg")


def to_png(data: bytes) -> bytes | None:
    """The picture as a PNG with the same pixels, or None if it cannot be read (an EMF drawing, JBIG2)."""
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        image.load()  # an animated GIF keeps its first frame
    except Exception:
        return None
    if image.mode not in _PNG_MODES:
        alpha = "A" in image.getbands() or "transparency" in image.info
        image = image.convert("RGBA" if alpha else "RGB")
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


def viewable(name: str, data: bytes) -> tuple[str, bytes]:
    """The picture as it is kept: a PNG, JPG or animated GIF unchanged (renamed if its name says otherwise), anything
    else as PNG.

    One that cannot be read is returned as it is; nothing is lost.
    """
    stem, suffix = posixpath.splitext(name)
    found = kind(data)
    if found:
        return (name, data) if is_viewable(name, data) else (f"{stem}.{found}", data)
    png = to_png(data)
    return (f"{stem}.png", png) if png is not None else (name, data)


PHOTO_BYTES = 300_000  # a PNG this large or larger may be a photograph better stored as JPG
