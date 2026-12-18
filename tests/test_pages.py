import re
"""A PDF's pages say each thing once: no running footer, one copy of a built-up slide, its title first."""

from course_copilot.refs.pages import Page, running_lines, slide_title, tidy

FOOTER = "January 10, 2025 Joins"
ROW = "123 Jack TA 50000"  # a row of the running example, shown on most slides: content, not a footer


def slide(number: int, title: str, *lines: str, footer: bool = True) -> Page:
    text = "\n".join([*lines[:1], title, *lines[1:], *([f"{FOOTER} {number}"] if footer else [])])
    sizes = [(36.0, title), *((18.0, line) for line in lines)]
    return Page(number, text, sizes)


def deck() -> list[Page]:
    return [
        slide(1, "Keys", ROW, "A key identifies a row."),
        slide(2, "Keys", ROW, "A key identifies a row.", "A foreign key refers to another table."),
        slide(3, "Keys", ROW, "A key identifies a row.", "A foreign key refers to another table.", "Example: car"),
        slide(4, "Joins", ROW, "Nested loop semantics", "Does DISTINCT fix it?"),
        slide(5, "Joins", ROW, "Nested loop semantics"),  # a callout went away: not a build
        slide(6, "Outer joins", ROW, "LEFT OUTER JOIN keeps unmatched rows"),
    ]


def test_a_footer_carries_the_page_number_and_a_repeated_example_row_is_kept():
    assert running_lines(deck(), slides=True) == [(FOOTER, True)]
    # A document's running header has no page number, and is the same on nearly every page.
    pages = [Page(n, f"Course | Spec\nSection {n} of the text") for n in range(1, 6)]
    assert running_lines(pages) == [("Course | Spec", False)]
    blocks, meta = tidy(deck(), slides=True)
    text = "\n".join(blocks)
    # Said once, as a note, on the first slide that shows it: its date first, without the page number.
    assert meta == {} and text.count("January 10, 2025") == 1 and "_Footer: January 10, 2025 · Joins_" in text
    assert text.count(ROW) >= 3  # on every slide that is not collapsed


def test_a_built_up_slide_is_said_once_and_every_page_keeps_its_heading():
    blocks, meta = tidy(deck(), slides=True)
    assert [block.splitlines()[0] for block in blocks] == [f"## Page {n}" for n in range(1, 7)]
    assert "completed on page 3 (build 1 of 3)" in blocks[0] and "completed on page 3 (build 2 of 3)" in blocks[1]
    # Each step says what it adds, so the order the slide reveals its parts is kept.
    assert "What it shows" in blocks[0] and "A key identifies a row." in blocks[0]
    assert "What it adds" in blocks[1] and "A foreign key refers to another table." in blocks[1]
    assert "A key identifies a row." not in blocks[1]
    assert "Example: car" in blocks[2] and "Built up over pages 1–3" in blocks[2]
    # Page 4 had a line page 5 does not, so it is not a build, and nothing of it is lost.
    assert "Does DISTINCT fix it?" in blocks[3] and "completed" not in blocks[3]
    assert meta == {}


def test_the_title_comes_first_and_bullets_become_a_list():
    page = Page(1, "▪ Recap of keys\nKeys and Foreign Keys\n○ a detail", [(36.0, "Keys and Foreign Keys"),
                                                                       (18.0, "▪ Recap of keys"), (18.0, "○ a detail")])
    assert slide_title(page) == "Keys and Foreign Keys"
    blocks, _ = tidy([page], slides=True)
    assert blocks == ["## Page 1\n\n**Keys and Foreign Keys**\n\n- Recap of keys\n  - a detail"]


def test_a_document_page_keeps_its_headings_and_its_order():
    # Several headings in the largest type: a document's page, not a slide with one title.
    page = Page(1, "Introduction\nSome text.\nSetup\nMore text.", [(20.0, "Introduction"), (11.0, "Some text."),
                                                                  (20.0, "Setup"), (11.0, "More text.")])
    assert slide_title(page) is None
    pages = [Page(n, f"Chapter text {n}\nMore on {n}") for n in range(1, 6)]
    pages[1] = Page(2, "Chapter text 1\nMore on 1\nand more")  # would be a build on slides
    blocks, meta = tidy(pages, slides=False)
    assert all("completed" not in block for block in blocks) and "builds" not in meta


def test_footer_pieces_dates_and_bare_page_numbers_go_too():
    pages = []
    for n in range(1, 11):
        part = "Introduction" if n <= 3 else "Joins"
        pages.append(Page(n, f"Slide {n} text\nJanuary 8, 2025\n{part} {n}\n{n}"))
    pages[4] = Page(5, "Slide 5 text\nWe met on January 8, 2025\nJoins 5\n5")  # a date in a sentence is content
    blocks, meta = tidy(pages, slides=True)
    text = "\n".join(blocks)
    # The footer leaves every page and is said where it changes: "Introduction", the rarer one, on 3 pages, too.
    assert re.findall(r"## Page (\d+)\n\n_Footer: ([^\n]*)_", text) == [
        ("1", "January 8, 2025 · Introduction"), ("4", "January 8, 2025 · Joins")]
    body = re.sub(r"_Footer: [^\n]*_", "", text)
    assert "Introduction" not in body and "Joins" not in body
    assert "\nJanuary 8, 2025" not in body and "We met on January 8, 2025" in text
    assert all(f"\n{n}\n" not in block + "\n" for n, block in enumerate(blocks, 1)) and meta == {}


def test_a_footer_does_not_take_the_same_words_without_a_page_number():
    pages = [Page(1, "Aggregates\nJanuary 17, 2025")] + [Page(n, f"Slide {n}\nAggregates {n}") for n in range(2, 8)]
    blocks, _ = tidy(pages, slides=True)
    assert "Aggregates" in blocks[0] and blocks[1].count("Aggregates") == 1  # the note where the footer starts
    assert all("Aggregates" not in block for block in blocks[2:])


def test_code_in_a_monospaced_font_is_fenced_with_its_indentation():
    query = ["    WITH (", "  SELECT username, COUNT(*) AS count", "     FROM Teaches", "     (", "  GROUP BY username", ") AS C;"]
    page = Page(2, "\n".join(["SOLUTION 2:", "", *query, "", "", "", "Explained in words."]), [], query)
    blocks, _ = tidy([page], slides=False)
    text = blocks[0]
    assert "```sql\n    WITH (\n  SELECT username, COUNT(*) AS count\n     FROM Teaches\n     (\n" in text and text.count("```") == 2
    assert "\n\n\n" not in text.split("```sql")[1].split("```")[0]
    assert text.endswith("Explained in words.") and text.startswith("## Page 2\n\nSOLUTION 2:")


def test_slides_with_the_same_text_collapse_and_a_footer_low_on_the_page_goes():
    pages = [Page(1, "Joins\nNested loops\n12 January 10, 2025 Joins", bottom=["12 January 10, 2025 Joins"]),
             Page(2, "Joins\nNested loops\n2 January 10, 2025 Joins", bottom=["2 January 10, 2025 Joins"]),
             Page(3, "Joins\nNested loops\nJoin\n3 January 10, 2025 Joins", bottom=["Join", "3 January 10, 2025 Joins"]),
             Page(4, "Outer joins\nJoin\n4 January 10, 2025 Joins", bottom=["Join", "4 January 10, 2025 Joins"]),
             Page(5, "Keys\nJoin\n5 January 10, 2025 Joins", bottom=["Join", "5 January 10, 2025 Joins"])]
    blocks, meta = tidy(pages, slides=True)
    text = "\n".join(blocks)
    # Low on the page, numbered and repeated: a footer, said once, without its page number.
    assert text.count("January 10, 2025") == 1 and "_Footer: January 10, 2025 · Joins_" in text
    assert text.count("Join\n") + text.endswith("Join") >= 2  # a label low on the slide is content: it stays
    assert "completed on page 3" in blocks[0] and "completed on page 3" in blocks[1]  # the same text: one slide


def test_a_page_without_text_keeps_its_heading_and_documents_get_lists():
    blocks, _ = tidy([Page(1, "Intro\n● first point\n● second point\n \n \n- a dash"), Page(2, "")], slides=False)
    assert blocks[0] == "## Page 1\n\nIntro\n- first point\n- second point\n\n- a dash"
    assert blocks[1] == "## Page 2\n\n_No text on this page: it is a picture. See the original._"


def test_two_queries_one_after_another_are_two_code_blocks():
    lines = ["SELECT a", "FROM r;", "", "SELECT b", "FROM s;"]
    blocks, _ = tidy([Page(1, "\n".join(["Two queries", *lines]), mono=lines)], slides=False)
    assert blocks[0].count("```sql") == 2


def test_a_transcribed_page_keeps_its_words_and_takes_the_new_build_note():
    from course_copilot.refs.store import keep_pages

    old = "## Page 3\n\n**Keys**\n\n| a | b |\n|---|---|\n\n## Page 4\n\nOld text.\n"
    new = "## Page 3\n\nKeys a b flattened\n\n_Built up over pages 1–3: earlier pages say what each step adds._\n\n## Page 4\n\nNew text.\n"
    kept = keep_pages(new, old, [3])
    assert "| a | b |" in kept and "flattened" not in kept  # the reader's transcription stays
    assert "_Built up over pages 1–3" in kept and "New text." in kept
    assert keep_pages(kept, kept, [3]).count("Built up over pages") == 1  # never doubled on a later re-add


def test_a_picture_is_shown_on_the_page_that_completes_its_build_once():
    from course_copilot.refs.parse import _Pictures, _with_pictures

    big, other = b"x" * 3000, b"y" * 3000
    pages = ["## Page 1\n\n_An earlier build of the slide completed on page 2 (build 1 of 2)._",
             "## Page 2\n\n**Plan**", "## Page 3\n\nNext.", "## Page 4\n\nTiny icon."]
    shown = {1: [("d/page-01-1.png", big)], 2: [("d/page-02-1.png", big)], 3: [("d/page-03-1.png", other)],
             4: [("d/page-04-1.png", b"z" * 10)]}
    pictures = _Pictures("../media/")
    out = _with_pictures(pages, shown, pictures)
    assert "![" not in out[0]  # the build only points ahead
    assert out[1].count("![](../media/d/page-01-1.png)") == 1 and "page-02-1" not in out[1]  # one picture, once
    assert out[2].endswith("![](../media/d/page-03-1.png)") and "![" not in out[3]
    assert [name for name, _ in pictures.media] == ["d/page-01-1.png", "d/page-03-1.png", "d/page-04-1.png"]


def test_a_transcribed_page_keeps_its_pictures_and_their_descriptions():
    from course_copilot.refs.store import carry_descriptions, keep_pages

    old = "## Page 2\n\n| a | b |\n\n![Described: a B+ tree of height 2.](../media/d/p2.png)\n"
    new = "## Page 2\n\nab flattened\n\n![](../media/d/p2.png)\n\n![](../media/d/p2b.png)\n"
    kept = carry_descriptions(keep_pages(new, old, [2]), old)
    assert "| a | b |" in kept and "flattened" not in kept and kept.count("p2.png") == 1
    assert "![Described: a B+ tree of height 2.](../media/d/p2.png)" in kept and "![](../media/d/p2b.png)" in kept
    # A file written again with no page fixed still keeps what someone said its pictures show.
    assert "![Described: a B+ tree" in carry_descriptions(new, old)


def test_a_build_step_is_transcribed_under_its_pointer(tmp_path):
    from course_copilot import frontmatter
    from course_copilot.refs.store import Library

    lib = Library(tmp_path / "lib")
    folder = tmp_path / "lib" / "deck"
    (folder / "text").mkdir(parents=True)
    (folder / "context.md").write_text(frontmatter.join({"type": "reference", "id": "deck", "title": "Deck",
                                                         "kind": "course", "origin": "x", "added": "2026-12-09"},
                                                        ""), encoding="utf-8")
    body = ("## Page 1\n\n**Group by**\n\n_An earlier build of the slide completed on page 2 (build 1 of 2)._ "
            "_What it shows:_\n\nname Revenue year\nAcme 100000 1995\n\n## Page 2\n\n**Group by**\n\nAll.\n")
    (folder / "text" / "d.pdf.md").write_text(frontmatter.join({"type": "reference-text", "content": "extracted"}, body),
                                              encoding="utf-8")
    lib.index("deck")
    result = lib.fix_page("deck", "d.pdf.md", 1, "| name | Revenue | year |\n|---|---|---|\n| Acme | 100000 | 1995 |")
    assert result["build_step"] and result["transcribed_pages"] == "1"
    _, text = frontmatter.split((folder / "text" / "d.pdf.md").read_text(encoding="utf-8"))
    page1 = text.split("## Page 2")[0]
    assert ("**Group by**\n\n_An earlier build of the slide completed on page 2 (build 1 of 2)._ _What it shows:_\n\n"
            "| name | Revenue | year |") in page1 and "Acme 100000 1995" not in page1
    assert [r["section"] for r in lib.search("Acme revenue")["results"]] == []  # still left out of search


def test_transcribed_pages_are_written_and_read_as_ranges():
    from course_copilot.refs.store import page_ranges, transcribed_pages

    assert page_ranges({1, 2, 3, 5, 7, 8}) == "1-3, 5, 7-8"
    assert transcribed_pages({"transcribed_pages": "1-3, 5, 7-8"}) == {1, 2, 3, 5, 7, 8}
    assert transcribed_pages({"transcribed_pages": 9}) == {9}


def test_a_transcribed_page_takes_the_new_footer_note_under_its_heading():
    from course_copilot.refs.store import keep_pages

    old = "## Page 2\n\n_Footer: Jan 8, 2025 · Old_\n\n| a | b |\n"
    new = "## Page 2\n\n_Footer: January 8, 2025 · Joins_\n\na b\n"
    kept = keep_pages(new, old, [2])
    assert kept.startswith("## Page 2\n\n_Footer: January 8, 2025 · Joins_\n\n| a | b |") and "Old" not in kept


def test_a_picture_moved_by_the_new_reading_is_not_kept_twice():
    from course_copilot.refs.store import carry_descriptions, keep_pages

    old = ("## Page 1\n\nA\n\n![Described: a tree.](../media/d/p.png)\n\n## Page 2\n\nB\n")
    new = ("## Page 1\n\nA raw\n\n## Page 2\n\nB raw\n\n![](../media/d/p.png)\n")
    kept = carry_descriptions(keep_pages(new, old, [1, 2]), old)
    assert kept.count("p.png") == 1 and "## Page 2\n\nB\n\n![Described: a tree.](../media/d/p.png)" in kept

