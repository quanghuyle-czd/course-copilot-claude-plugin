"""Symbol-font codes and styled math letters become characters a reader and a search can use."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot.cli import main
from course_copilot.refs import glyphs, parse


@pytest.fixture
def refs(tmp_path: Path):
    def run(*args: str) -> dict:
        result = CliRunner().invoke(main, ["refs", "--library", str(tmp_path / "library"), *args])
        payload = json.loads(result.stdout)
        assert payload["ok"], payload
        return payload

    return run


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
    objects = [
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
    ]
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


def test_one_code_means_different_characters_in_symbol_and_wingdings():
    assert glyphs.tidy("", [("/BCDEEE+Wingdings-Regular", "")]) == "\U0001F868"  # left arrow
    assert glyphs.tidy("", [("/SymbolMT", "")]) == "⇓"  # down double arrow
    assert glyphs.tidy("( h)", [("/SymbolMT", "")]) == "(≠ h)"


def test_codes_are_left_alone_when_the_font_is_unknown_or_the_fonts_disagree():
    assert glyphs.tidy("") == ""
    assert glyphs.tidy("", [("/ArialMT", "")]) == ""
    assert glyphs.tidy("", [("/Symbol", ""), ("/Wingdings", "")]) == ""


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
    text = parse.parse_file(pdf, "slides.pdf").documents[0].markdown
    assert "A\U0001F868A+100" in text
    assert "h2 ≠ h" in text
    assert not glyphs.PRIVATE_USE.search(text)


def test_styled_math_is_searchable_after_adding(refs, tmp_path: Path):
    notes = tmp_path / "notes.md"
    notes.write_text("# Selection\n\n\U0001D70E(\U0001D477\U0001D482\U0001D49A\U0001D493\U0001D490\U0001D48D\U0001D48D)\n",
                     encoding="utf-8")
    refs("add", str(notes), "--kind", "other", "--title", "Selection notes")
    hits = refs("search", "Payroll")["results"]
    assert hits and hits[0]["ref"] == "selection-notes"
