"""Reading material in other formats as markdown: what each converter keeps, and what it refuses."""

import io
import json
import random
import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner
from PIL import Image

from course_copilot import markdown as markdown_links
from course_copilot.cli import main
from course_copilot.convert import ConvertError, page_blocks
from course_copilot.convert import glyphs, images, parse
from course_copilot.convert.parse import parse_file
from course_copilot.convert.render import render
from course_copilot.convert.transcript import link_at, to_markdown
from course_copilot.markdown import first_heading

FIXTURES = Path(__file__).parent / "fixtures"


def convert(path: Path) -> parse.Parsed:
    return parse_file(path, path.name)


def text_of(path: Path) -> str:
    return convert(path).documents[0].markdown


# ---- builders ---------------------------------------------------------------------------


def _pdf(objects: list[bytes]) -> bytes:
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


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF with one line of text per page."""
    count = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(count))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 3 0 R >> >> >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    return _pdf(objects)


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
    return _pdf(objects)


def _cmap(codes: dict[int, int]) -> bytes:
    """A ToUnicode CMap sending each one-byte code to a code point, as PDFs made by Office do."""
    pairs = "\n".join(f"<{code:02X}> <{target:04X}>" for code, target in codes.items())
    return (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CMapName /Test def 1 begincodespacerange <00> <FF> endcodespacerange\n"
        f"{len(codes)} beginbfchar\n{pairs}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end"
    ).encode()


def make_symbol_pdf() -> bytes:
    """One page: Helvetica text, a Wingdings arrow and a Symbol not-equal, both mapped to private-use codes."""
    wingdings = _cmap({0xDF: 0xF0DF})
    symbol = _cmap({0xB9: 0xF0B9})
    stream = (b"BT /F1 12 Tf 72 720 Td (A) Tj /F2 12 Tf (\\337) Tj /F1 12 Tf (A+100) Tj ET\n"
              b"BT /F1 12 Tf 72 700 Td (h2 ) Tj /F3 12 Tf (\\271) Tj /F1 12 Tf ( h) Tj ET")
    return _pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R "
        b"/Resources << /Font << /F1 3 0 R /F2 6 0 R /F3 8 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /TrueType /BaseFont /BCDEEE+Wingdings-Regular /ToUnicode 7 0 R >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(wingdings), wingdings),
        b"<< /Type /Font /Subtype /TrueType /BaseFont /SymbolMT /ToUnicode 9 0 R >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(symbol), symbol),
    ])


def make_epub(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf"/></rootfiles></container>',
        )
        archive.writestr(
            "OEBPS/content.opf",
            '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<metadata><dc:title>Thinking in Bets</dc:title><dc:creator>A. Author</dc:creator></metadata>"
            '<manifest><item id="c1" href="ch1.xhtml"/><item id="c2" href="ch2.xhtml"/></manifest>'
            '<spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>',
        )
        archive.writestr("OEBPS/ch1.xhtml", "<html><body><h1>Decisions</h1><p>Outcomes are not decisions.</p></body></html>")
        archive.writestr("OEBPS/ch2.xhtml", "<html><body><h1>Calibration</h1><p>State your confidence.</p></body></html>")


def picture(size: int = 64, seed: int = 1) -> bytes:
    """A PNG of noise, which does not compress: `size` 64 is about 12 KB, a real figure; 4 is an icon."""
    noise = random.Random(seed).randbytes(size * size * 3)
    out = io.BytesIO()
    Image.frombytes("RGB", (size, size), noise).save(out, "PNG")
    return out.getvalue()


def make_deck(path: Path) -> None:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    logo = picture(seed=9)
    deck = Presentation()
    deck.core_properties.title = "Sampling methods"
    first = deck.slides.add_slide(deck.slide_layouts[1])  # title and content
    first.shapes.title.text = "Why sample?"
    body = first.placeholders[1].text_frame
    body.text = "Populations are large"
    sub = body.add_paragraph()
    sub.text = "Censuses are costly"
    sub.level = 1
    first.notes_slide.notes_text_frame.text = "Mention the 1936 Literary Digest poll."
    first.shapes.add_picture(io.BytesIO(logo), Inches(8), Inches(0))
    first.shapes.add_picture(io.BytesIO(picture(size=4)), Inches(0), Inches(0))  # a bullet icon

    second = deck.slides.add_slide(deck.slide_layouts[5])  # title only
    second.shapes.title.text = "Bias in pictures"
    second.shapes.add_picture(io.BytesIO(picture(seed=2)), Inches(1), Inches(2))
    second.shapes.add_picture(io.BytesIO(logo), Inches(8), Inches(0))  # the same logo again
    table = second.shapes.add_table(2, 2, Inches(1), Inches(4), Inches(4), Inches(1)).table
    for (row, column), text in {(0, 0): "Method", (0, 1): "Risk", (1, 0): "Convenience", (1, 1): "High"}.items():
        table.cell(row, column).text = text
    second.notes_slide.notes_text_frame.text = "A telephone poll misses households without a landline."

    third = deck.slides.add_slide(deck.slide_layouts[5])
    third.shapes.title.text = "Response rates"
    data = CategoryChartData()
    data.categories = ["Mail", "Phone"]
    data.add_series("2010", (41, 28))
    data.add_series("2020", (33, 9.5))
    third.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(6), Inches(4), data)
    deck.save(str(path))


def noise(size: int = 48, seed: int = 1) -> Image.Image:
    """A picture that does not compress, so it is big enough to count as a figure."""
    rnd = random.Random(seed)
    shot = Image.new("RGB", (size, size))
    shot.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(size * size)])
    return shot


def encoded(shot: Image.Image, form: str, **options) -> bytes:
    out = io.BytesIO()
    shot.save(out, form, **options)
    return out.getvalue()


def pixels(data: bytes) -> bytes:
    return Image.open(io.BytesIO(data)).convert("RGB").tobytes()


def gif(frames: int) -> bytes:
    """A GIF of noise with this many frames, each different."""
    shots = [noise(seed=seed).convert("P") for seed in range(1, frames + 1)]
    return encoded(shots[0], "GIF", save_all=frames > 1, append_images=shots[1:], duration=100, loop=0)


def _png(color: tuple[int, int, int]) -> str:
    import base64

    data = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(data, format="PNG")
    return base64.b64encode(data.getvalue()).decode()


def _database(path: Path, people: int) -> Path:
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(path)) as db:
        db.executescript("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT, note TEXT, photo BLOB);"
                         "CREATE TABLE teams (id INTEGER PRIMARY KEY, name TEXT);"
                         "CREATE INDEX people_by_name ON people(name);"
                         "CREATE VIEW named AS SELECT name FROM people;"
                         "CREATE TRIGGER no_empty BEFORE INSERT ON teams BEGIN SELECT RAISE(ABORT, 'x') "
                         "WHERE NEW.name = ''; END;")
        db.executemany("INSERT INTO people VALUES (?, ?, ?, ?)",
                       [(n, f"Person {n}", "It's a long note " * 80, b"\x00\x01") for n in range(1, people + 1)])
        db.execute("INSERT INTO teams VALUES (1, 'Cubs')")
        db.commit()
    return path


# ---- PDFs -------------------------------------------------------------------------------


def test_a_pdf_is_read_page_by_page(tmp_path: Path):
    pdf = tmp_path / "handbook.pdf"
    pdf.write_bytes(make_pdf(["Regression predicts an outcome", "Residuals measure the error"]))
    parsed = convert(pdf)
    [document] = parsed.documents
    assert (document.path, document.source, document.title) == ("handbook.pdf.md", "handbook.pdf", "handbook")
    pages = page_blocks(document.markdown)
    assert sorted(pages) == [1, 2]
    assert "Regression predicts an outcome" in pages[1] and "Residuals measure the error" in pages[2]


def test_unreadable_pdf_is_reported(tmp_path: Path):
    pdf = tmp_path / "broken.pdf"
    pdf.write_bytes(b"this is not a pdf")
    with pytest.raises(ConvertError, match="broken.pdf"):
        convert(pdf)


def test_pdf_text_flags_symbols_it_cannot_read_and_keeps_placeholders():
    assert parse._unreadable_symbols("/ABCDEF+CambriaMath", '!"#')
    assert not parse._unreadable_symbols("/ABCDEF+CambriaMath", "⋈")
    assert parse._unreadable_symbols("/QVNNCK+SymbolMT", "s")
    assert not parse._unreadable_symbols("/BJHIXR+Calibri", "!")
    assert parse._note_unread("## Page 3\n\ntext", {3}).endswith(parse.UNREAD_NOTE)
    assert parse._note_unread("## Page 4\n\ntext", {3}) == "## Page 4\n\ntext"
    escaped = parse._escape_angles("CREATE VIEW <name> AS <query>; `<kept>` <https://x.org>\n```\n<also kept>\n```")
    assert escaped.startswith("CREATE VIEW \\<name> AS \\<query>; `<kept>` <https://x.org>")
    assert "\n<also kept>\n" in escaped


def test_angle_brackets_stay_bare_in_code_under_a_list_item():
    text = "- ```sql\n  <name>\n  ```\n<name>"
    assert parse._escape_angles(text) == "- ```sql\n  <name>\n  ```\n\\<name>"


# ---- symbol fonts and styled math -------------------------------------------------------

WINGDINGS_ARROW = "\uf0df"  # one private-use code, a different character in each symbol font
SYMBOL_NOT_EQUAL = "\uf0b9"


def test_one_code_means_different_characters_in_symbol_and_wingdings():
    assert glyphs.tidy(WINGDINGS_ARROW, [("/BCDEEE+Wingdings-Regular", WINGDINGS_ARROW)]) == "\U0001F868"  # left arrow
    assert glyphs.tidy(WINGDINGS_ARROW, [("/SymbolMT", WINGDINGS_ARROW)]) == "⇓"  # down double arrow
    assert glyphs.tidy(f"({SYMBOL_NOT_EQUAL} h)", [("/SymbolMT", SYMBOL_NOT_EQUAL)]) == "(≠ h)"


def test_codes_are_left_alone_when_the_font_is_unknown_or_the_fonts_disagree():
    code = WINGDINGS_ARROW
    assert glyphs.tidy(code) == code
    assert glyphs.tidy(code, [("/ArialMT", code)]) == code
    assert glyphs.tidy(code, [("/Symbol", code), ("/Wingdings", code)]) == code


def test_wingdings_2_and_3_are_told_apart_from_wingdings():
    assert glyphs.table_for("/ABCDEF+Wingdings3") is glyphs.TABLES["wingdings3"]
    assert glyphs.table_for("/Wingdings2") is glyphs.TABLES["wingdings2"]
    assert glyphs.table_for("/Wingdings-Regular") is glyphs.TABLES["wingdings"]
    assert glyphs.table_for("/Helvetica") is None


def test_styled_math_letters_become_plain_but_meaningful_styles_stay():
    styled = "\U0001D70E\U0001D45B\U0001D44E\U0001D45A\U0001D452(\U0001D477\U0001D482\U0001D49A)"  # σname(Pay), bold P
    assert glyphs.plain_math(styled) == "σname(Pay)"
    assert glyphs.plain_math("ℎ") == "h"  # the italic h, which Unicode keeps outside the math block
    assert glyphs.plain_math("\U0001D53D \U0001D49C \U0001D504 ℝ") == "\U0001D53D \U0001D49C \U0001D504 ℝ"


def test_a_pdf_page_reads_its_symbol_fonts(tmp_path: Path):
    pdf = tmp_path / "slides.pdf"
    pdf.write_bytes(make_symbol_pdf())
    text = text_of(pdf)
    assert "A\U0001F868A+100" in text
    assert "h2 ≠ h" in text
    assert not glyphs.PRIVATE_USE.search(text)


def test_styled_math_in_any_file_is_written_as_plain_letters(tmp_path: Path):
    notes = tmp_path / "notes.md"
    notes.write_text("# Selection\n\n\U0001D70E(\U0001D477\U0001D482\U0001D49A\U0001D493\U0001D490\U0001D48D\U0001D48D)\n",
                     encoding="utf-8", newline="\n")
    assert "σ(Payroll)" in text_of(notes)


# ---- pictures ---------------------------------------------------------------------------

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


def test_an_animated_gif_is_kept_as_it_is_and_a_still_one_becomes_a_png():
    moving, still = gif(3), gif(1)
    assert images.is_animated(moving) and not images.is_animated(still)
    assert images.viewable("a/b.gif", moving) == ("a/b.gif", moving)  # as a PNG it would keep one frame
    assert images.viewable("a/b.image", moving) == ("a/b.gif", moving)
    name, data = images.viewable("a/b.gif", still)
    assert name == "a/b.png" and pixels(data) == pixels(still)


def test_a_pdfs_pictures_are_kept_as_png_or_jpg(tmp_path: Path):
    pdf = tmp_path / "slides.pdf"
    pdf.write_bytes(pdf_with_pictures([("A diagram", [("JPXDecode", JP2)]), ("A photo", [("DCTDecode", JPG)])]))
    parsed = convert(pdf)
    media = dict(parsed.media)
    assert sorted(media) == ["slides.pdf/page-01-1.png", "slides.pdf/page-02-1.jpg"]
    assert pixels(media["slides.pdf/page-01-1.png"]) == PICTURE.convert("RGB").tobytes()
    assert media["slides.pdf/page-02-1.jpg"] == JPG  # the JPEG the PDF stores, not decoded and encoded again
    text = parsed.documents[0].markdown
    assert "![](../media/slides.pdf/page-01-1.png)" in text and ".jp2" not in text


def test_figures_come_out_of_word_files_and_pdfs(tmp_path: Path):
    import docx
    from docx.shared import Inches
    from pypdf import PdfReader, PdfWriter

    handout = docx.Document()
    handout.add_heading("Lab 2", 1)
    handout.add_heading("Histograms", 2)
    handout.add_paragraph("Figure 1 shows a right-skewed histogram of household income.")
    handout.add_picture(io.BytesIO(picture(seed=3)), width=Inches(2))
    handout.save(tmp_path / "lab2.docx")
    parsed = convert(tmp_path / "lab2.docx")
    assert len(parsed.media) == 1
    name, _ = parsed.media[0]
    section = parsed.documents[0].markdown.split("Histograms", 1)[1]
    assert "right-skewed histogram" in section and f"(../media/{name})" in section

    # A PDF: pictures embedded in a page are shown on that page.
    photo = io.BytesIO()
    Image.open(io.BytesIO(picture(seed=4))).save(photo, "PDF")
    writer = PdfWriter()
    for source in (io.BytesIO(make_pdf(["Boxplots compare groups."])), photo):
        for page in PdfReader(source).pages:
            writer.add_page(page)
    writer.write(tmp_path / "notes.pdf")
    parsed = convert(tmp_path / "notes.pdf")
    [(name, _)] = parsed.media
    assert name.startswith("notes.pdf/page-02-1.")  # PIL stores it as a JPEG, which is kept as it is
    pages = page_blocks(parsed.documents[0].markdown)
    assert f"(../media/{name})" in pages[2] and "media/" not in pages[1]


# ---- slide decks ------------------------------------------------------------------------


def test_slide_deck_text_is_extracted_with_charts_as_tables(tmp_path: Path):
    make_deck(tmp_path / "deck.pptx")
    parsed = convert(tmp_path / "deck.pptx")
    assert parsed.title == "Sampling methods" and len(parsed.documents) == 1
    slides = parsed.documents[0].markdown
    assert "## Slide 1: Why sample?\n\n- Populations are large\n  - Censuses are costly" in slides
    assert "### Speaker notes\n\nMention the 1936 Literary Digest poll." in slides
    assert "## Slide 2: Bias in pictures\n\n| Method | Risk |\n| --- | --- |\n| Convenience | High |" in slides
    # A chart comes through as its numbers, which a picture of it could only approximate.
    assert "| | 2010 | 2020 |\n| --- | --- | --- |\n| Mail | 41 | 33 |\n| Phone | 28 | 9.5 |" in slides
    assert "## Slide 3: Response rates" in slides


def test_a_decks_figures_are_kept_once_and_shown_in_their_slide(tmp_path: Path):
    make_deck(tmp_path / "deck.pptx")
    parsed = convert(tmp_path / "deck.pptx")
    # The logo counts once however often it appears; the bullet icon is kept but too small to be a figure.
    assert sorted(name for name, _ in parsed.media) == [
        "deck.pptx/slide-01-1.png", "deck.pptx/slide-01-2.png", "deck.pptx/slide-02-1.png"]
    assert dict(parsed.media)["deck.pptx/slide-02-1.png"] == picture(seed=2)
    body = parsed.documents[0].markdown
    slide = body.split("## Slide 2: Bias in pictures")[1].split("## Slide 3")[0]
    # Its alt text waits for someone to look at it.
    assert "![](../media/deck.pptx/slide-02-1.png)" in slide and body.count("slide-01-1.png") == 1
    assert "slide-01-2.png" not in body  # the icon is saved, not shown as a figure
    assert parsed.documents[0].content == "extracted"


def test_a_hidden_slide_is_marked_and_recorded(tmp_path: Path):
    from pptx import Presentation

    made = Presentation()
    for number, title in enumerate(["Alpha", "Bravo", "Charlie", "Delta"], 1):
        slide = made.slides.add_slide(made.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text_frame.text = f"Notes on {title.lower()}"
        if number == 2:
            slide.element.set("show", "0")
    made.save(str(tmp_path / "four.pptx"))
    document = convert(tmp_path / "four.pptx").documents[0]
    assert document.meta == {"slides": 4, "hidden_slides": [2]}
    bravo = document.markdown.split("## Slide 2: Bravo")[1].split("## Slide 3")[0]
    assert "Hidden slide" in bravo and "Hidden slide" not in document.markdown.split("## Slide 2")[0]


def test_unreadable_slide_deck_is_reported(tmp_path: Path):
    (tmp_path / "broken.pptx").write_bytes(b"not a deck")
    with pytest.raises(ConvertError, match="cannot read this slide deck"):
        convert(tmp_path / "broken.pptx")


def test_a_keynote_deck_is_named_for_what_it_is(tmp_path: Path):
    deck = tmp_path / "lecture0.key"
    deck.write_bytes(b"PK\x03\x04 not really a deck")
    with pytest.raises(ConvertError, match="Keynote deck"):
        convert(deck)


def test_decks_and_word_files_are_rendered_where_libreoffice_exists(tmp_path: Path, office):
    make_deck(tmp_path / "deck.pptx")
    make_deck(tmp_path / "broken deck.pptx")
    rendered = render([tmp_path / "deck.pptx", tmp_path / "broken deck.pptx"])
    assert rendered[tmp_path / "deck.pptx"].startswith(b"%PDF")
    assert rendered[tmp_path / "broken deck.pptx"].startswith("LibreOffice produced no PDF for this file")


def test_without_libreoffice_nothing_is_rendered_and_the_gap_is_named(tmp_path: Path):
    make_deck(tmp_path / "deck.pptx")
    reason = render([tmp_path / "deck.pptx"])[tmp_path / "deck.pptx"]
    assert isinstance(reason, str) and "LibreOffice is not installed" in reason and "export the file as a PDF" in reason
    # Converting needs no LibreOffice.
    result = CliRunner().invoke(main, ["convert", str(tmp_path / "deck.pptx")])
    payload = json.loads(result.stdout)
    assert payload["ok"] and payload["pictures"] == 3 and "Literary Digest" in payload["markdown"]


# ---- EPUB -------------------------------------------------------------------------------


def test_epub_becomes_one_file_per_chapter(tmp_path: Path):
    make_epub(tmp_path / "bets.epub")
    parsed = convert(tmp_path / "bets.epub")
    assert (parsed.title, parsed.author) == ("Thinking in Bets", "A. Author")
    assert [document.path for document in parsed.documents] == ["bets.epub/OEBPS/ch1.xhtml.md",
                                                                 "bets.epub/OEBPS/ch2.xhtml.md"]
    second = parsed.documents[1]
    assert second.source == "bets.epub" and first_heading(second.markdown) == "Calibration"
    assert "State your confidence." in second.markdown


# ---- HTML -------------------------------------------------------------------------------


def test_html_file(tmp_path: Path):
    page = tmp_path / "lesson.html"
    page.write_text(
        "<html><head><title>Variance</title><script>alert('x')</script></head>"
        "<body><h1>Variance</h1><p>Spread around the mean.</p><h2>Units</h2><p>Squared units.</p></body></html>",
        encoding="utf-8", newline="\n",
    )
    parsed = convert(page)
    markdown = parsed.documents[0].markdown
    assert parsed.title == "Variance" and parsed.documents[0].path == "lesson.html.md"
    assert "# Variance" in markdown and "## Units\n\nSquared units." in markdown
    assert "alert" not in markdown


def test_a_web_page_keeps_its_headings_links_code_lists_and_math():
    html = """<html><head><title>HW3</title></head><body><nav><a href="/">Home</a></nav>
    <div id="toc">Contents</div><main><h1>HW3</h1><h2>Getting started</h2>
    <p>Get the <a href="hw3/data.zip">dataset</a> and name the column <code>total
    time</code>.</p><ol type="a"><li>Find tails</li><li>Count carriers</li></ol>
    <p>Schedule <span class="arithmatex">\\(R_1(X)\\)</span> then <span class="arithmatex">\\[W_2(Y)\\]</span></p>
    <pre><code class="language-sql">SELECT *
FROM flights;</code></pre></main><footer>UW</footer></body></html>"""
    markdown, title = parse.web_page_markdown(html, "https://example.edu/cse344/topics/hw3.html")
    assert title == "HW3"
    assert "## Getting started" in markdown and "Contents" not in markdown and "Home" not in markdown
    assert "UW" not in markdown
    assert "[dataset](https://example.edu/cse344/topics/hw3/data.zip)" in markdown
    assert "`total time`" in markdown
    assert "a. Find tails" in markdown and "b. Count carriers" in markdown
    assert "$R_1(X)$" in markdown and "$$W_2(Y)$$" in markdown
    assert "```sql\nSELECT *\nFROM flights;\n```" in markdown


def test_an_address_written_as_plain_text_keeps_its_underscores():
    markdown, _ = parse.html_to_markdown(
        "<p>See https://drive.google.com/file/d/abc_def/view.</p>"
        "<p>(at https://example.org/a_b) and snake_case</p>"
        "<p><code>https://example.org/x_y</code> <a href='https://example.org/p_q'>kept</a></p>"
    )
    assert "<https://drive.google.com/file/d/abc_def/view>." in markdown
    assert "(at <https://example.org/a_b>)" in markdown
    assert "snake\\_case" in markdown  # ordinary text is escaped as before
    assert "`https://example.org/x_y`" in markdown
    assert "[kept](https://example.org/p_q)" in markdown


def test_html_keeps_what_markdown_would_lose():
    markdown, _ = parse.html_to_markdown(
        '<h3><img src="a b/x 1.png"></h3><h3><a id="_b1"></a>Part One</h3><h2></h2>'
        "<p><a href='#_b1'>to part one</a> <a href='#_gone'>nowhere</a></p>"
        "<p>Game ( <u>name</u>, publisher )</p>"
        "<p><strong>Students(</strong><strong><u>id</u></strong><strong>, name)</strong></p>"
        "<p>F<sup>h</sup> = 341<sup>3</sup>, H<sub>2</sub>O</p>"
        "<p>$$\\pi_{L}F$$ and snake_case</p>"
    )
    assert "![](a%20b/x%201.png)" in markdown  # out of the heading, and a target with no spaces
    assert "### Part One" in markdown and "[to part one](#part-one)" in markdown
    assert "nowhere" in markdown and "#_gone" not in markdown
    assert not any(line.strip("# ") == "" and line.startswith("#") for line in markdown.splitlines())
    assert "Game ( <u>name</u>, publisher )" in markdown
    assert "**Students(<u>id</u>, name)**" in markdown
    assert "F<sup>h</sup> = 341<sup>3</sup>, H<sub>2</sub>O" in markdown
    assert "$$\\pi_{L}F$$" in markdown and "snake\\_case" in markdown


def test_code_on_several_lines_outside_pre_stays_a_block():
    markdown, _ = parse.html_to_markdown('<p>Run:</p><code>MATCH (a)\nRETURN a.name_x</code><p>and <code>one_line</code></p>')
    assert "```\nMATCH (a)\nRETURN a.name_x\n```" in markdown
    assert "`one_line`" in markdown


def test_list_items_a_page_leaves_open_are_items_of_their_own():
    html = """<html><body><p>Grading:</p>
    <ul><li> Assignments: 35%
        <ul><li> PSET 1: 3%
            <li> PSET 2: 5%
        </ul>
    <li> Quizzes: 15% each
    <li><p> Project: 30%
    <li> Participation: 5%
    </ul>
    <ol><li> Why?
        <li> How?
    </ol><p>After.</p></body></html>"""
    for read in (parse.web_page_markdown, parse.html_to_markdown):
        lines = [line.replace("*", "-", 1).replace("+", "-", 1).rstrip() for line in read(html)[0].splitlines()
                 if line.strip()]
        assert lines == ["Grading:", "- Assignments: 35%", "  - PSET 1: 3%", "  - PSET 2: 5%", "- Quizzes: 15% each",
                         "- Project: 30%", "- Participation: 5%", "1. Why?", "2. How?", "After."]


def test_list_items_in_no_list_start_lines_of_their_own():
    markdown, _ = parse.web_page_markdown("<body><p>The reading is<li> <a href='https://x.org/a'>One</a>, by A"
                                          "<li> Two</p></body>")
    assert [line for line in markdown.splitlines() if line.strip()] == [
        "The reading is", "- [One](https://x.org/a), by A", "- Two"]


def test_closed_lists_are_written_as_before():
    html = ("<ul><li>A<ul><li>A1</li><li>A2</li></ul></li><li>B</li></ul>"
            "<ol><li>One<ul><li>x</li></ul></li><li>Two</li></ol>")
    assert parse.web_page_markdown(html)[0].splitlines() == [
        "- A", "  - A1", "  - A2", "- B", "", "1. One", "   - x", "2. Two"]


def test_code_a_gitbook_page_sends_late_is_kept_in_its_place():
    """Its code blocks come after the article, for a script to move, and only its script data names their language."""
    html = (FIXTURES / "gitbook-streamed.html").read_text(encoding="utf-8")
    markdown, _ = parse.web_page_markdown(html, "https://example.gitbook.io/project/iterators")
    assert markdown.splitlines() == [
        "# Iterators", "",
        "An iterator can go back to a mark:", "",
        "```java",
        "Iterator<Integer> iter = numbers();",
        "if (iter.hasNext()) {",
        "    iter.next(); // returns 1",
        "}",
        "```", "",
        "Run it:", "",
        "```bash", "$ java Main", "```", "",
        "It prints the plan:", "",
        "```", "-> Join (cost=6)", "        -> Scan (cost=3)", "```", "",
        "That is all.",
    ]


def test_parts_of_a_streamed_page_replace_what_shows_while_they_load():
    html = ("<body><main><h1>Notes</h1><!--$?--><template id='B:0'></template><p>Loading<!--$-->...<!--/$--></p><!--/$-->"
            "<p>After</p><!--$?--><template id='B:9'></template><p>Never came</p><!--/$--></main>"
            "<div hidden id='S:0'><p>First</p><template id='P:a'></template><p>Third</p></div>"
            "<div hidden id='S:a'><p>Second</p></div></body>")
    assert parse.web_page_markdown(html)[0].split("\n\n") == ["# Notes", "First", "Second", "Third", "After", "Never came"]


# ---- code, text and data ----------------------------------------------------------------


def test_code_files_are_kept_as_code_and_datasets_and_binaries_are_refused(tmp_path: Path):
    java = tmp_path / "HW2.java"
    java.write_text("public class HW2 {\n  // join the flights\n}\n", encoding="utf-8", newline="\n")
    sql = tmp_path / "schema.sql"
    sql.write_text("CREATE TABLE Flights (fid INT);\n", encoding="utf-8", newline="\n")
    assert "```java\npublic class HW2 {" in text_of(java)
    assert convert(java).documents[0].path == "HW2.java.md"
    assert "```sql\nCREATE TABLE Flights (fid INT);\n```" in text_of(sql)

    data = tmp_path / "data.json"
    data.write_text("[" + "1,\n" * 120_000 + "1]", encoding="utf-8", newline="\n")  # a dataset: too big
    with pytest.raises(ConvertError, match="dataset"):
        convert(data)
    jar = tmp_path / "lib.jar"
    jar.write_bytes(b"\x00binary")
    with pytest.raises(ConvertError, match="unsupported file type"):
        convert(jar)


def test_code_a_server_sent_as_text_is_fenced_and_prose_is_not(tmp_path: Path):
    java = tmp_path / "hw1.java.txt"
    java.write_text("import java.util.*;\n\nclass Flight { List<Flight> next; }\n", encoding="utf-8", newline="\n")
    demo = tmp_path / "lec02_demo.txt"
    demo.write_text(
        ".mode column\n.header ON\n\nCREATE TABLE payroll (\n  user_id INT,\n  name TEXT\n);\n\n"
        "SELECT * FROM payroll;\nSELECT name FROM payroll WHERE user_id = 1;\n", encoding="utf-8", newline="\n")
    notes = tmp_path / "notes.txt"
    notes.write_text("I'm James. Welcome to the course.\n\nA relation is a set of tuples.\n"
                     "Tables show it in some order.\nThat order means nothing.\nMore prose here.\n",
                     encoding="utf-8", newline="\n")
    assert "```java\nimport java.util.*;" in text_of(java)
    assert "```sql\n.mode column" in text_of(demo)
    assert "```" not in text_of(notes)


def test_a_notebook_is_read_as_its_cells_and_outputs(tmp_path: Path):
    long_output = "".join(f"row {n}\n" for n in range(1, 46))
    notebook = {
        "metadata": {"kernelspec": {"language": "python", "name": "python3"}},
        "nbformat": 4,
        "cells": [
            {"cell_type": "markdown", "source": ["# Homework 0\n", "\n", "Answer in SQL.\n"]},
            {"cell_type": "markdown", "source": "![schema](attachment:schema.png) and "
                                                "![lost](attachment:nowhere.png)",
             "attachments": {"schema.png": {"image/png": _png((200, 0, 0))}}},
            {"cell_type": "markdown", "source": f'<img src="data:image/png;base64,{_png((0, 200, 0))}" width=300>'},
            {"cell_type": "code", "source": "%%sql\nSELECT * FROM Users", "outputs": [
                {"output_type": "stream", "name": "stdout", "text": long_output}]},
            {"cell_type": "code", "source": ["x = 1 / 0"], "outputs": [
                {"output_type": "error", "ename": "ZeroDivisionError", "evalue": "division by zero",
                 "traceback": ["..."]}]},
            {"cell_type": "code", "source": "plot()", "outputs": [
                {"output_type": "display_data", "data": {"image/png": _png((0, 0, 200)),
                                                         "text/plain": "<Figure size 640x480 with 1 Axes>"}},
                {"output_type": "execute_result", "data": {"text/html": "<table></table>"}}]},
            {"cell_type": "code", "source": "", "outputs": []},
            {"cell_type": "raw", "source": "raw text"},
        ],
    }
    path = tmp_path / "hw0.ipynb"
    path.write_text(json.dumps(notebook), encoding="utf-8", newline="\n")
    parsed = convert(path)
    body = parsed.documents[0].markdown.lstrip("\n")
    assert body.startswith("# Homework 0\n\nAnswer in SQL.\n\n![schema](../media/hw0.ipynb/image-1.png) and "
                           "(a picture embedded in the notebook, lost, is not kept)\n\n"
                           "![](../media/hw0.ipynb/image-2.png)\n\n```sql\n%%sql\nSELECT * FROM Users\n```\n\n"
                           "Output:\n\n```text\nrow 1\n")
    assert "row 40\n… (5 more lines of output)\n```" in body and "row 41" not in body
    assert "```python\nx = 1 / 0\n```\n\nOutput:\n\n```text\nZeroDivisionError: division by zero\n```" in body
    assert ("```python\nplot()\n```\n\nOutput:\n\n```text\n(an HTML output is not kept)\n```\n\n"
            "![](../media/hw0.ipynb/image-3.png)") in body
    assert "Figure size" not in body and body.rstrip("\n").endswith("```\nraw text\n```")
    assert sorted(name for name, _ in parsed.media) == [f"hw0.ipynb/image-{n}.png" for n in (1, 2, 3)]


def test_a_notebook_that_is_not_json_is_refused_with_a_reason(tmp_path: Path):
    broken = tmp_path / "broken.ipynb"
    broken.write_text("{not json", encoding="utf-8", newline="\n")
    with pytest.raises(ConvertError, match="not a readable Jupyter notebook"):
        convert(broken)


def test_a_small_sqlite_database_is_read_whole_as_sql(tmp_path: Path):
    parsed = convert(_database(tmp_path / "league.db", 3))
    document = parsed.documents[0]
    assert document.meta == {"held": "whole"} and parsed.raw is None  # the original is kept as it is
    assert "```sql\n-- league.db, whole, written out as SQL with sqlite3's iterdump." in document.markdown
    assert "INSERT INTO \"people\" VALUES(3,'Person 3'" in document.markdown
    assert "CREATE TRIGGER no_empty" in document.markdown


def test_a_large_sqlite_database_is_held_as_its_schema_and_first_rows(tmp_path: Path):
    parsed = convert(_database(tmp_path / "league.sqlite", 3000))
    document = parsed.documents[0]
    body, held = document.markdown, document.meta["held"]
    # 200 rows of each table would make the SQL too long, so fewer are held; the schema is whole all the same.
    assert held == "schema and first 100 rows of each table, of 3,001 rows"
    assert f"-- league.sqlite: its {held}." in body
    assert "-- people: 3,000 rows; the first 100:" in body and "-- teams: 1 rows; the first 1:" in body
    assert "VALUES(100, 'Person 100', 'It''s a long note" in body and "'Person 101'" not in body
    assert "X'0001'" in body
    for statement in ("CREATE TABLE people", "CREATE INDEX people_by_name", "CREATE VIEW named",
                      "CREATE TRIGGER no_empty"):
        assert statement in body
    assert len(body.encode()) <= 200_000 + 1000
    # The original cannot be rebuilt from what is held, so what stands in for it is the SQL that was written.
    name, data = parsed.raw
    assert name == "league.sqlite.sql" and document.source == name and data.decode("utf-8") in body


def test_a_duckdb_file_is_refused_by_name_whatever_it_is_called(tmp_path: Path):
    duck = tmp_path / "lahman.db"
    duck.write_bytes(b"\x00" * 8 + b"DUCK" + b"\x00" * 100)
    with pytest.raises(ConvertError, match="lahman.db is a DuckDB database"):
        convert(duck)
    other = tmp_path / "data.sqlite"
    other.write_bytes(b"not a database at all")
    with pytest.raises(ConvertError, match="not a SQLite database"):
        convert(other)


def test_a_long_csv_is_held_as_its_header_and_first_rows(tmp_path: Path):
    big = tmp_path / "batting.csv"
    big.write_text("player,year,runs\n" + "".join(f"p{n},2024,{n % 90}\n" for n in range(1, 50_001)),
                   encoding="utf-8", newline="\n")
    assert big.stat().st_size > 200_000
    parsed = convert(big)
    document = parsed.documents[0]
    assert document.meta == {"held": "header and first 200 of 50,000 rows"}
    assert ("This file holds its header and first 200 of 50,000 rows.\n\n```csv\nplayer,year,runs\np1,2024,1\n"
            in document.markdown)
    assert "p200,2024," in document.markdown and "p201," not in document.markdown
    # What stands in for the original is its header and the rows held, under its own name.
    name, data = parsed.raw
    kept = data.decode("utf-8").splitlines()
    assert name == "batting.csv" and len(kept) == 201 and kept[0] == "player,year,runs" and kept[-1].startswith("p200,")

    small = tmp_path / "teams.tsv"
    small.write_text("team\tcity\nCubs\tChicago\n", encoding="utf-8", newline="\n")
    parsed = convert(small)
    assert parsed.documents[0].meta is None and parsed.raw is None and "Cubs\tChicago" in parsed.documents[0].markdown


# ---- captions and transcripts -----------------------------------------------------------

SRT = """1
00:00:01,000 --> 00:00:04,000
Welcome to the talk.

2
00:00:04,000 --> 00:00:09,000
Today: base rates.

3
00:03:10,500 --> 00:03:15,000
Now the medical test example.
"""


def test_a_transcript_is_sections_of_speech_with_links_to_the_moment():
    url = "https://www.youtube.com/watch?v=abc123&list=xyz"
    body = to_markdown(SRT, url, "Transcript of Bayes Talk")
    assert body.startswith("# Transcript of Bayes Talk\n\n")
    assert ("## 00:01\n\n[Play from 00:01](https://www.youtube.com/watch?v=abc123&list=xyz&t=1s)\n\n"
            "Welcome to the talk. Today: base rates.") in body
    assert ("## 03:10\n\n[Play from 03:10](https://www.youtube.com/watch?v=abc123&list=xyz&t=190s)\n\n"
            "Now the medical test example.") in body


def test_transcripts_in_other_formats():
    url = "https://lms.example.com/video/9"  # a host with no known "open at" link
    # Pasted text with a timestamp line before each passage.
    body = to_markdown("0:00\nHello everyone.\n0:45\nLet us recap variance.\n4:00\nNow covariance.\n", url, "Lecture 9")
    assert "## 00:00\n\nHello everyone. Let us recap variance." in body and "## 04:00\n\nNow covariance." in body
    assert "Play from" not in body and body.count("## ") == 2

    # WebVTT, with styling tags and a rolling caption that repeats the previous line.
    body = to_markdown("WEBVTT\n\n00:01.000 --> 00:03.000\n<v Ana>Hello <c>there</c>\n\n00:03.000 --> 00:05.000\n"
                       "Hello there\n", url, "Lecture 9")
    assert body.rstrip().endswith("## 00:01\n\nHello there")

    # No timestamps at all: kept as written.
    body = to_markdown("Just prose about the 10:30 seminar, with no cues.\n", url, "Transcript of Lecture 9")
    assert body == "# Transcript of Lecture 9\n\nJust prose about the 10:30 seminar, with no cues."


def test_captions_keep_angle_brackets_that_are_speech():
    captions = ("WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\n"
                '<v Dana>the syntax "CREATE INDEX <name> on <table>".</v>\n\n'
                "2\n00:00:04.000 --> 00:00:06.000\n<i>in italics</i> and <c.yellow>colour</c> A &amp; B\n")
    markdown = to_markdown(captions, "", "T")
    assert 'the syntax "CREATE INDEX \\<name> on \\<table>".' in markdown
    assert "in italics and colour A & B" in markdown and "<v" not in markdown and "<i>" not in markdown


def test_links_to_a_moment_only_where_the_host_is_known():
    assert link_at("https://youtu.be/abc123?t=5", 190) == "https://youtu.be/abc123?t=190s"
    assert link_at("https://vimeo.com/12345", 190) == "https://vimeo.com/12345#t=190s"
    assert link_at("https://cdn.example.com/talks/intro.mp4", 190) == "https://cdn.example.com/talks/intro.mp4#t=190"
    assert link_at("https://lms.example.com/video/9", 190) is None


# ---- markdown read from converted text --------------------------------------------------


def test_doc_path():
    assert parse.doc_path("a/b.md") == "a/b.md"
    assert parse.doc_path("a/b.pdf") == "a/b.pdf.md"


def test_the_first_heading_sees_a_fence_on_a_list_items_line():
    assert first_heading("- ```\n# a comment\n```\n\n# Title\n") == "Title"


def test_links_and_titles_skip_code_under_a_list_item():
    text = "- ```\n  # a comment\n  [a](in-code.md)\n  ```\n\n# Title\n\n[b](b.md)\n\n```\nnever closed\n\n[c](c.md)\n"
    assert markdown_links.first_h1(text) == "Title"
    assert markdown_links.relative_links(text) == ["b.md", "c.md"]


def test_a_link_target_with_a_space_is_found():
    text = '![](a%20b/c d.png) [t](x.md "title") [a](<a b.md>) [e](a%20b.md)\n```\n[c](in code.md)\n```'
    assert markdown_links.spaced_links(text) == ["a%20b/c d.png"]
