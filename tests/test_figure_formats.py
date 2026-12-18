"""Figures are kept as PNG or JPG: a PNG or JPG byte for byte, anything else as a PNG of the same pixels."""

import io
import json
import random
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner
from PIL import Image

from course_copilot import frontmatter
from course_copilot.cli import main
from course_copilot.refs import images


def noise(size: int = 48, seed: int = 1) -> Image.Image:
    """A picture that does not compress, so it is big enough to count as a figure."""
    rnd = random.Random(seed)
    picture = Image.new("RGB", (size, size))
    picture.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(size * size)])
    return picture


def encoded(picture: Image.Image, form: str, **options) -> bytes:
    out = io.BytesIO()
    picture.save(out, form, **options)
    return out.getvalue()


def pixels(data: bytes) -> bytes:
    return Image.open(io.BytesIO(data)).convert("RGB").tobytes()


def pdf_with_pictures(pages: list[tuple[str, list[tuple[str, bytes]]]]) -> bytes:
    """A PDF whose pages each have a line of text and pictures stored with the given filter (JPXDecode, DCTDecode)."""
    objects: list[bytes | None] = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
                                   b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text, pictures in pages:
        names = []
        for kind, data in pictures:
            objects.append(b"<< /Type /XObject /Subtype /Image /Width 48 /Height 48 /ColorSpace /DeviceRGB "
                           b"/BitsPerComponent 8 /Filter /%s /Length %d >>\nstream\n%s\nendstream"
                           % (kind.encode(), len(data), data))
            names.append(len(objects))
        draw = "".join(f"q 100 0 0 100 72 {400 - 120 * i} cm /Im{i} Do Q " for i in range(len(names)))
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET {draw}".encode()
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        content = len(objects)
        shown = " ".join(f"/Im{i} {number} 0 R" for i, number in enumerate(names))
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R "
                       f"/Resources << /Font << /F1 3 0 R >> /XObject << {shown} >> >> >>".encode())
        kids.append(len(objects))
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(f'{kid} 0 R' for kid in kids)}] /Count {len(kids)} >>".encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def run(*args: str, ok: bool = True) -> dict:
    result = CliRunner().invoke(main, list(args))
    payload = json.loads(result.stdout)
    assert payload["ok"] is ok, payload
    return payload


@pytest.fixture
def refs(tmp_path: Path):
    library = tmp_path / "library"

    def call(*args: str, ok: bool = True) -> dict:
        return run("refs", "--library", str(library), *args, ok=ok)

    call.path = library
    return call


PICTURE = noise()
JP2 = encoded(PICTURE, "JPEG2000", irreversible=False)  # lossless, as CSE 344's are
JPG = encoded(PICTURE, "JPEG", quality=90)


def test_a_png_or_jpg_is_kept_as_it_is_and_anything_else_becomes_a_png_of_the_same_pixels():
    png = encoded(PICTURE, "PNG")
    assert images.viewable("a/b.png", png) == ("a/b.png", png)
    assert images.viewable("a/b.jpg", JPG) == ("a/b.jpg", JPG)
    assert images.viewable("a/b.jpeg", JPG) == ("a/b.jpeg", JPG)
    assert images.viewable("a/b.gif", JPG) == ("a/b.jpg", JPG)  # named wrongly: renamed, not re-encoded
    for form, options in (("JPEG2000", {"irreversible": False}), ("GIF", {}), ("TIFF", {}), ("BMP", {}),
                          ("WEBP", {"lossless": True})):
        name, data = images.viewable(f"a/b.{form.lower()}", encoded(PICTURE.convert("P") if form == "GIF" else PICTURE,
                                                                   form, **options))
        assert name == "a/b.png" and images.kind(data) == "png"
        expected = PICTURE.convert("P").convert("RGB") if form == "GIF" else PICTURE
        assert pixels(data) == expected.convert("RGB").tobytes(), form
    assert images.viewable("a/b.svg", b"<svg/>") == ("a/b.svg", b"<svg/>")  # nothing here reads it: left as it is


def test_a_pdfs_pictures_are_kept_as_png_or_jpg(refs, tmp_path: Path):
    pdf = tmp_path / "slides.pdf"
    pdf.write_bytes(pdf_with_pictures([("A diagram", [("JPXDecode", JP2)]), ("A photo", [("DCTDecode", JPG)])]))
    ref = refs("add", str(pdf), "--kind", "course", "--title", "Slides")["ref"]
    media = refs.path / ref / "media" / "slides.pdf"
    assert sorted(path.name for path in media.iterdir()) == ["page-01-1.png", "page-02-1.jpg"]
    assert pixels((media / "page-01-1.png").read_bytes()) == PICTURE.convert("RGB").tobytes()
    assert (media / "page-02-1.jpg").read_bytes() == JPG  # the JPEG the PDF stores, not decoded and encoded again
    text = (refs.path / ref / "text" / "slides.pdf.md").read_text(encoding="utf-8")
    assert "![](../media/slides.pdf/page-01-1.png)" in text and ".jp2" not in text


def test_an_older_references_jpeg_2000_figures_are_converted_in_place_keeping_their_ids(refs, tmp_path: Path):
    pdf = tmp_path / "slides.pdf"
    pdf.write_bytes(pdf_with_pictures([("A diagram of joins", [("JPXDecode", JP2)]), ("A photo", [("DCTDecode", JPG)])]))
    ref = refs("add", str(pdf), "--kind", "course", "--title", "Slides")["ref"]
    folder = refs.path / ref
    # As the tool kept it before: the JPEG 2000 as it came out of the PDF, and a description someone wrote.
    (folder / "media" / "slides.pdf" / "page-01-1.png").unlink()
    (folder / "media" / "slides.pdf" / "page-01-1.jp2").write_bytes(JP2)
    text_path = folder / "text" / "slides.pdf.md"
    text_path.write_text(text_path.read_text(encoding="utf-8").replace(
        "![](../media/slides.pdf/page-01-1.png)", "![Described: two tables joined on a key](../media/slides.pdf/page-01-1.jp2)"),
        encoding="utf-8")
    refs("reindex")
    figure = refs("search", "tables joined", "--figures")["results"][0]
    assert figure["image"].endswith("page-01-1.jp2")

    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    run("refs", "--library", str(refs.path), "share", ref, "--path", str(checkout))
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    assert [(problem["ref"], Path(problem["path"]).name) for problem in problems] == [(ref, "page-01-1.jp2")]
    assert "not PNG, JPG or an animated GIF" in problems[0]["problem"] and "--fix" in problems[0]["problem"]

    converted = refs("convert-figures", ref)
    assert converted["converted"] == [{"from": "media/slides.pdf/page-01-1.jp2", "to": "media/slides.pdf/page-01-1.png"}]
    assert not (folder / "media" / "slides.pdf" / "page-01-1.jp2").exists()
    assert pixels((folder / "media" / "slides.pdf" / "page-01-1.png").read_bytes()) == PICTURE.convert("RGB").tobytes()
    assert (folder / "media" / "slides.pdf" / "page-02-1.jpg").read_bytes() == JPG  # untouched
    assert ("![Described: two tables joined on a key](../media/slides.pdf/page-01-1.png)"
            in text_path.read_text(encoding="utf-8"))
    meta = frontmatter.split((folder / "context.md").read_text(encoding="utf-8"))[0]
    assert "renamed_media" not in meta  # the tool's bookkeeping sits beside the pictures, not in what readers read
    assert yaml.safe_load((folder / "media" / ".renamed.yaml").read_text(encoding="utf-8")) == {
        "media/slides.pdf/page-01-1.png": "media/slides.pdf/page-01-1.jp2"}
    again = refs("figure", figure["figure"])  # the same id: credits and searches made before still lead to it
    assert again["image"].endswith("page-01-1.png") and again["description"] == "two tables joined on a key"
    assert refs("search", "tables joined", "--figures")["results"][0]["figure"] == figure["figure"]
    assert "details" not in refs("show", ref)  # the record is the tool's, not a detail to filter on
    assert refs("convert-figures", ref)["converted"] == []

    # The shared checkout is converted where it is.
    fixed = run("refs", "check", "--path", str(checkout), "--fix")
    assert fixed["problems"] == [] and any(ref in place for place in fixed["fixed"])
    shared = next(checkout.rglob(f"{ref}/media/slides.pdf"))
    assert sorted(path.name for path in shared.iterdir()) == ["page-01-1.png", "page-02-1.jpg"]


def test_adding_a_source_again_converts_what_it_left_behind(refs, tmp_path: Path):
    pdf = tmp_path / "slides.pdf"
    pdf.write_bytes(pdf_with_pictures([("A diagram of joins", [("JPXDecode", JP2)])]))
    ref = refs("add", str(pdf), "--kind", "course", "--title", "Slides")["ref"]
    folder = refs.path / ref
    (folder / "media" / "slides.pdf" / "page-01-1.png").unlink()
    (folder / "media" / "slides.pdf" / "page-01-1.jp2").write_bytes(JP2)
    text_path = folder / "text" / "slides.pdf.md"
    text_path.write_text(text_path.read_text(encoding="utf-8").replace(".png", ".jp2"), encoding="utf-8")
    refs("reindex")
    before = refs("search", "diagram joins", "--figures")["results"][0]["figure"]

    added = refs("add", str(pdf), "--into", ref, "--replace")
    assert added["figures_converted"] == [{"from": "media/slides.pdf/page-01-1.jp2", "to": "media/slides.pdf/page-01-1.png"}]
    assert sorted(path.name for path in (folder / "media" / "slides.pdf").iterdir()) == ["page-01-1.png"]
    assert refs("search", "diagram joins", "--figures")["results"][0]["figure"] == before


def gif(frames: int) -> bytes:
    """A GIF of noise with this many frames, each different."""
    shots = [noise(seed=seed).convert("P") for seed in range(1, frames + 1)]
    return encoded(shots[0], "GIF", save_all=frames > 1, append_images=shots[1:], duration=100, loop=0)


def test_an_animated_gif_is_kept_as_it_is_and_a_still_one_becomes_a_png(refs, tmp_path: Path):
    moving, still = gif(3), gif(1)
    assert images.is_animated(moving) and not images.is_animated(still)
    assert images.viewable("a/b.gif", moving) == ("a/b.gif", moving)  # as a PNG it would keep one frame
    assert images.viewable("a/b.image", moving) == ("a/b.gif", moving)
    name, data = images.viewable("a/b.gif", still)
    assert name == "a/b.png" and pixels(data) == pixels(still)

    # In a reference: check accepts the animated one only, and converting leaves it alone.
    pdf = tmp_path / "slides.pdf"
    pdf.write_bytes(pdf_with_pictures([("Locks over time", [("DCTDecode", JPG)])]))
    ref = refs("add", str(pdf), "--kind", "course", "--title", "Slides")["ref"]
    folder = refs.path / ref
    (folder / "media" / "slides.pdf" / "moving.gif").write_bytes(moving)
    (folder / "media" / "slides.pdf" / "still.gif").write_bytes(still)
    text_path = folder / "text" / "slides.pdf.md"
    text_path.write_text(text_path.read_text(encoding="utf-8") + "\n![](../media/slides.pdf/moving.gif)\n\n"
                         "![](../media/slides.pdf/still.gif)\n", encoding="utf-8")
    refs("reindex")
    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    run("refs", "--library", str(refs.path), "share", ref, "--path", str(checkout))
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    assert [Path(problem["path"]).name for problem in problems] == ["still.gif"]

    converted = refs("convert-figures", ref)["converted"]
    assert converted == [{"from": "media/slides.pdf/still.gif", "to": "media/slides.pdf/still.png"}]
    assert (folder / "media" / "slides.pdf" / "moving.gif").read_bytes() == moving
    text = text_path.read_text(encoding="utf-8")
    assert "![](../media/slides.pdf/moving.gif)" in text and "![](../media/slides.pdf/still.png)" in text

