"""Pictures kept in a reference's media/ are PNG or JPG, which every browser, forge and image reader shows.

A PNG or JPG is kept byte for byte: a JPG taken from a PDF is already lossy, and as PNG it would only grow.
So is an animated GIF: as a PNG it would keep only its first frame, and a web page's pictures are kept nowhere
else. Anything else (JPEG 2000, a GIF of one frame, TIFF, BMP, WebP) is converted to PNG, which loses nothing.
Never to JPG on the way in.

Afterwards `slimmed` keeps media/ small: a picture larger than MAX_SIDE on its longest side is shrunk to it, and a
large PNG of a photograph (opaque, many colours) becomes a JPG. Diagrams, screenshots and transparent pictures stay PNG.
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

    One that cannot be read is returned as it is; `course refs check` reports it.
    """
    stem, suffix = posixpath.splitext(name)
    found = kind(data)
    if found:
        return (name, data) if is_viewable(name, data) else (f"{stem}.{found}", data)
    png = to_png(data)
    return (f"{stem}.png", png) if png is not None else (name, data)


MAX_SIDE = 1600  # longest side, in pixels, a kept picture needs: more than a screen shows of a figure
PHOTO_BYTES = 300_000  # a PNG this large or larger may be a photograph better stored as JPG
PHOTO_COLOURS = 2048  # a photograph shows more colours than this in a 128 x 128 sample; a diagram or screenshot fewer
JPG_QUALITY = 85
_SAVING = 0.9  # a picture is written again only when that makes it at least 10% smaller


def _transparent(image) -> bool:
    if "transparency" in image.info:
        return True
    if "A" not in image.getbands():
        return False
    return image.getchannel("A").getextrema()[0] < 255  # an alpha channel that hides nothing does not count


def _photo_like(image) -> bool:
    from PIL import Image

    sample = image.convert("RGB").resize((128, 128), Image.NEAREST)  # nearest: no blended colours of its own
    return sample.getcolors(PHOTO_COLOURS) is None


def slimmed(name: str, data: bytes) -> tuple[str, bytes] | None:
    """The picture smaller, as it would be kept, or None when it is best left as it is.

    - Its longest side is cut to MAX_SIDE pixels.
    - A PNG of PHOTO_BYTES or more that is opaque and photo-like becomes a JPG (quality JPG_QUALITY), when that at
      least halves it; then its name ends in .jpg. Any other PNG stays PNG, and a JPG stays JPG.
    - An animated GIF, or a picture that cannot be read, is left alone, and so is anything that would shrink by
      less than 10%.
    """
    found = kind(data)
    if found not in ("png", "jpg"):
        return None
    try:
        from PIL import Image, ImageOps

        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception:
        return None
    resized = max(image.size) > MAX_SIDE
    if resized:
        if found == "jpg":
            image = ImageOps.exif_transpose(image)  # its pixels upright, as a viewer shows them
        if image.mode not in ("RGB", "RGBA", "L", "LA"):
            image = image.convert("RGBA" if _transparent(image) else "RGB")
        image.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    stem = posixpath.splitext(name)[0]
    best: tuple[str, bytes] | None = None
    if found == "jpg":
        if resized:
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=JPG_QUALITY, optimize=True)
            best = (f"{stem}.jpg", out.getvalue())
    else:
        png = data
        if resized:
            out = io.BytesIO()
            image.save(out, "PNG", optimize=True)
            png = out.getvalue()
            best = (f"{stem}.png", png)
        if len(png) >= PHOTO_BYTES and not _transparent(image) and _photo_like(image):
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=JPG_QUALITY, optimize=True)
            if len(out.getvalue()) * 2 <= len(png):
                best = (f"{stem}.jpg", out.getvalue())
    if best is None or len(best[1]) > len(data) * _SAVING:
        return None
    return best
