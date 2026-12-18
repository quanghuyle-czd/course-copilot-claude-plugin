"""Works a course uses, linked by reference id, and the catalogue entry that makes any reference findable."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main

OUTLINE = """## Summary

An introductory statistics course.

## Outline

### Week 1: Sampling

- Required: [Lohr, Sampling: Design and Analysis, ch. 2](ref:lohr-sampling)
- Optional: [Groves (2006), Nonresponse rates and bias](<ref:groves-2006#abstract>)

### Week 2: Inference

- Required: [Lohr, ch. 3](ref:lohr-sampling)
"""


def run(*args: str, ok: bool = True) -> dict:
    result = CliRunner().invoke(main, list(args))
    payload = json.loads(result.stdout)
    assert payload["ok"] is ok, payload
    assert result.exit_code == (0 if ok else 1)
    return payload


@pytest.fixture
def refs(tmp_path: Path):
    library = tmp_path / "library"

    def call(*args: str, ok: bool = True) -> dict:
        return run("refs", "--library", str(library), *args, ok=ok)

    call.path = library
    return call


@pytest.fixture
def course(refs, tmp_path: Path) -> str:
    folder = tmp_path / "Stats"
    folder.mkdir()
    (folder / "syllabus.md").write_text("# Syllabus\n\nWe sample, then infer.\n", encoding="utf-8")
    ref = refs("add", str(folder), "--kind", "course", "--meta", "level=undergraduate")["ref"]
    notes = tmp_path / "outline.md"
    notes.write_text(OUTLINE, encoding="utf-8")
    refs("notes", ref, str(notes), "--based-on", "description")
    return ref


def add_book(refs) -> str:
    """A textbook we can only cite: no text, only our metadata."""
    return refs("link", "https://openlibrary.org/isbn/9780367279509", "--kind", "book", "--id", "lohr-sampling",
                "--title", "Sampling: Design and Analysis", "--author", "Sharon Lohr",
                "--meta", "edition=3", "--meta", "isbn=9780367279509", "--meta", "publisher=CRC Press")["ref"]


def test_a_course_lists_the_works_it_uses_before_and_after_they_are_collected(refs, course: str):
    uses = {entry["ref"]: entry for entry in refs("show", course)["uses"]}
    assert set(uses) == {"lohr-sampling", "groves-2006"}
    assert uses["lohr-sampling"]["in_library"] is False and uses["lohr-sampling"]["title"] is None
    lines = [where["line"] for where in uses["lohr-sampling"]["where"]]
    assert lines == ["- Required: [Lohr, Sampling: Design and Analysis, ch. 2](ref:lohr-sampling)",
                     "- Required: [Lohr, ch. 3](ref:lohr-sampling)"]
    assert uses["lohr-sampling"]["where"][0]["locator"].endswith("Week 1: Sampling")

    add_book(refs)
    uses = {entry["ref"]: entry for entry in refs("show", course)["uses"]}
    assert uses["lohr-sampling"]["in_library"] is True and uses["lohr-sampling"]["title"] == "Sampling: Design and Analysis"
    used_by = refs("show", "lohr-sampling")["used_by"]
    assert [entry["ref"] for entry in used_by] == [course] and len(used_by[0]["where"]) == 2
    assert "uses" not in refs("show", "lohr-sampling")

    assert [entry["ref"] for entry in refs("list", "--uses", "lohr-sampling")["references"]] == [course]
    assert refs("list", "--uses", "groves-2006", "--where", "level=graduate")["references"] == []
    assert refs("search", "sample infer", "--uses", "lohr-sampling")["results"][0]["ref"] == course
    assert refs("search", "sample infer", "--uses", "nobody")["results"] == []


def test_uses_is_narrowed_by_the_first_word_of_the_line_that_links(refs, course: str, tmp_path: Path):
    folder = tmp_path / "Survey"
    folder.mkdir()
    (folder / "syllabus.md").write_text("# Syllabus\n\nWe sample with care.\n", encoding="utf-8")
    other = refs("add", str(folder), "--kind", "course", "--id", "survey")["ref"]
    notes = tmp_path / "survey.md"
    notes.write_text("## Works used\n\n- **Optional** (further reading): [Lohr](ref:lohr-sampling)\n"
                     "- [Groves (2006)](ref:groves-2006), cited on a slide\n", encoding="utf-8")
    refs("notes", other, str(notes), "--based-on", "description")

    def using(work: str, word: str) -> list[str]:
        return [entry["ref"] for entry in refs("list", "--uses", work, "--uses-as", word)["references"]]

    assert using("lohr-sampling", "required") == [course]
    assert using("lohr-sampling", "OPTIONAL") == [other]  # any word, ignoring case, list marker and emphasis
    assert using("groves-2006", "optional") == [course]
    assert using("groves-2006", "groves") == []  # a line that starts with its link has no first word
    assert refs("search", "sample", "--uses", "lohr-sampling", "--uses-as", "required")["results"][0]["ref"] == course
    assert refs("search", "sample", "--uses", "lohr-sampling", "--uses-as", "cited")["results"] == []
    assert "--uses" in refs("list", "--uses-as", "required", ok=False)["error"]


def test_a_reference_with_no_text_is_found_by_its_catalogue_entry(refs):
    add_book(refs)
    hits = refs("search", "Lohr sampling design")["results"]
    assert hits[0]["ref"] == "lohr-sampling" and hits[0]["locator"] == "index.md › Catalogue entry"
    assert hits[0]["content"] == "described" and hits[0]["based_on"] == "description"
    assert hits[0]["path"].endswith("lohr-sampling/index.md")
    assert refs("search", "9780367279509")["results"][0]["ref"] == "lohr-sampling"
    entry = refs("get", hits[0]["section"])
    assert "Edition: 3" in entry["text"] and "Author: Sharon Lohr" in entry["text"]
    shown = refs("show", "lohr-sampling")
    assert all("Catalogue" not in section["locator"] for section in shown["sections"])
    assert refs("list")["references"][0]["sections"] == 0  # the catalogue entry is not counted as text


def test_check_lists_works_still_to_collect_without_failing(refs, course: str, tmp_path: Path, monkeypatch):
    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    run("refs", "--library", str(refs.path), "share", course, "--path", str(checkout))
    checked = run("refs", "check", "--path", str(checkout))
    assert checked["problems"] == []
    assert {entry["ref"]: entry["used_by"] for entry in checked["not_collected"]} == {
        "groves-2006": [course], "lohr-sampling": [course]}


CROSS = """# Profile

## Schedule

- Week 1: [the syllabus](text/syllabus.md), then [HW1](<text/hw1 sql.md>), which uses [its data](text/hw1%20sql.md#data)
- Reading: [Lohr, the first page](ref:lohr-sampling#context.md/contents)

## Cross-references

- [HW1](<text/hw1 sql.md#data>) → [the syllabus](text/syllabus.md): "late days as in the syllabus"
- [Home](index.md)
"""


@pytest.fixture
def linked_course(refs, tmp_path: Path) -> str:
    """A course whose profile links its own files, a section of one, and a section of a book."""
    folder = tmp_path / "Databases"
    folder.mkdir()
    (folder / "syllabus.md").write_text("# Syllabus\n\nLate days: four.\n", encoding="utf-8")
    (folder / "hw1 sql.md").write_text("# HW1\n\n## Data\n\nUse the flights data.\n", encoding="utf-8")
    ref = refs("add", str(folder), "--kind", "course")["ref"]
    book_notes = tmp_path / "book.md"
    book_notes.write_text("# Overview\n\n## Contents\n\n1. Introduction\n", encoding="utf-8")
    add_book(refs)
    refs("notes", "lohr-sampling", str(book_notes), "--based-on", "description")
    profile = tmp_path / "profile.md"
    profile.write_text(CROSS, encoding="utf-8")
    refs("notes", ref, str(profile), "--based-on", "description")
    return ref


def test_links_land_on_files_and_sections_inside_a_course_and_across_references(refs, linked_course: str):
    found = refs("links", linked_course)
    landings = [(entry["to"]["ref"], entry["to"].get("file"), entry["to"].get("heading")) for entry in found["links_to"]]
    assert (linked_course, "syllabus.md", None) in landings
    assert (linked_course, "hw1 sql.md", None) in landings
    assert (linked_course, "hw1 sql.md", "HW1 > Data") in landings
    assert ("lohr-sampling", "context.md", "Overview > Contents") in landings
    assert all("problem" not in entry["to"] for entry in found["links_to"])
    assert all(entry["to"].get("file") != "../index.md" for entry in found["links_to"])  # the homepage is no file link

    into_hw1 = refs("links", linked_course, "hw1 sql.md")
    assert {entry["from"]["file"] for entry in into_hw1["linked_from"]} == {"context.md"}
    assert len(into_hw1["linked_from"]) == 3

    book = refs("links", "lohr-sampling")
    assert [entry["from"]["ref"] for entry in book["linked_from"]] == [linked_course]
    assert book["linked_from"][0]["to"]["heading"] == "Overview > Contents"
    # Links among a course's own files do not make it a work the course uses.
    assert [entry["ref"] for entry in refs("show", linked_course)["uses"]] == ["lohr-sampling"]


def test_a_section_can_be_named_by_its_id(refs, linked_course: str):
    section = refs("search", "flights data", "--ref", linked_course)["results"][0]["section"]
    notes = refs("show", linked_course)["path"]
    profile = Path(notes) / "context.md"
    profile.write_text(profile.read_text(encoding="utf-8") + f"\n- [the data](ref:lohr-sampling#{section})\n"
                       f"- [the data again](ref:{linked_course}#{section})\n", encoding="utf-8")
    refs("reindex")
    landings = [entry["to"] for entry in refs("links", linked_course)["links_to"]]
    assert {"ref": linked_course, "file": "hw1 sql.md", "section": section, "heading": "HW1 > Data"} in landings
    assert any(entry["ref"] == "lohr-sampling" and "problem" in entry for entry in landings)


def test_check_reports_links_that_land_nowhere(refs, linked_course: str, tmp_path: Path):
    notes = Path(refs("show", linked_course)["path"]) / "context.md"
    notes.write_text(notes.read_text(encoding="utf-8") + "\n- [HW2](text/hw2.md)\n- [p. 9](ref:lohr-sampling#context.md/page-9)\n",
                     encoding="utf-8")
    refs("reindex")
    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    for ref in (linked_course, "lohr-sampling"):
        run("refs", "--library", str(refs.path), "share", ref, "--path", str(checkout))
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    broken = sorted(problem["problem"] for problem in problems if problem["problem"].startswith("broken link"))
    assert len(broken) == 2
    assert any("has no file 'hw2.md'" in problem for problem in broken)
    assert any("has no section 'page-9'" in problem for problem in broken)
    assert all(problem["ref"] == linked_course and problem["file"] == "context.md"
               for problem in problems if problem["problem"].startswith("broken link"))


def shared_check(refs, tmp_path: Path, *refs_: str) -> list[dict]:
    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    for ref in refs_:
        run("refs", "--library", str(refs.path), "share", ref, "--path", str(checkout))
    result = CliRunner().invoke(main, ["refs", "check", "--path", str(checkout)])
    return json.loads(result.stdout)["problems"]


def test_links_in_the_sources_own_pages_are_found_from_both_ends_and_checked(refs, tmp_path: Path):
    from test_refs import make_pdf

    folder = tmp_path / "Site"
    folder.mkdir()
    (folder / "slides.pdf").write_bytes(make_pdf(["Transactions", "JDBC PreparedStatements for HW6"]))
    (folder / "hw6.md").write_text("# HW6\n\n## Setup\n\nRead [the slides on JDBC](<slides.pdf.md#page-2>) first.\n",
                                   encoding="utf-8")
    (folder / "home.md").write_text("# Home\n\nSee [HW6](hw6.md#setup) and [the old notes](notes-2019.md).\n",
                                    encoding="utf-8")
    ref = refs("add", str(folder), "--kind", "course", "--no-render")["ref"]

    into_slides = refs("links", ref, "slides.pdf.md")["linked_from"]
    assert [(entry["from"]["file"], entry["from"]["heading"], entry["line"]) for entry in into_slides] == [
        ("hw6.md", "HW6 > Setup", "Read [the slides on JDBC](<slides.pdf.md#page-2>) first.")]
    assert into_slides[0]["to"]["heading"].endswith("Page 2")
    into_hw6 = refs("links", ref, "hw6.md")["linked_from"]
    assert [(entry["from"]["file"], entry["to"].get("heading")) for entry in into_hw6] == [("home.md", "HW6 > Setup")]
    # Links among a course's own pages do not make it a work it uses.
    assert "uses" not in refs("show", ref)

    problems = [problem for problem in shared_check(refs, tmp_path, ref) if problem["problem"].startswith("broken link")]
    assert len(problems) == 1 and problems[0]["file"] == "home.md" and "has no file 'notes-2019.md'" in problems[0]["problem"]


def page(title: str, body: str) -> bytes:
    return (f"<html><head><title>{title}</title></head><body><article><h1>{title}</h1>{body}"
            + "<p>Some words so the page has enough text to keep as it is laid out.</p>" * 4
            + "</article></body></html>").encode()


def test_a_pages_own_links_lead_to_the_copies_the_library_holds(refs, tmp_path: Path, monkeypatch):
    from course_copilot.refs import parse

    site = "https://courses.example.edu/db/25wi"
    pages = {
        f"{site}/schedule.html": page("Schedule", "<p>Week 1: <a href='topics/hw1.html#data'>HW1 data</a>, "
                                                  "<a href='topics/hw2.html'>HW2</a>, "
                                                  "<a href='http://courses.example.edu/db/25wi/topics/hw1.html#nowhere'>HW1 again</a>, "
                                                  "<a href='https://sqlite.org/lang.html'>SQLite</a>, "
                                                  "<a href='https://www.youtube.com/watch?v=abc'>the lecture</a>.</p>"),
        f"{site}/topics/hw1.html": page("HW1", "<h2 id='data'>Data</h2><p>Use the flights data.</p>"),
        f"{site}/topics/hw2.html": page("HW2", "<p>Back to <a href='../schedule.html'>the schedule</a>.</p>"),
    }
    monkeypatch.setattr("course_copilot.refs.ingest.fetch", lambda url: parse.Fetched(url, pages[url], ".html"))
    monkeypatch.setattr("course_copilot.refs.ingest.fetch_image", lambda url: None)
    refs("link", "https://www.youtube.com/watch?v=abc", "--kind", "video", "--title", "Lecture 1", "--id", "lecture-1")

    added = refs("add", f"{site}/schedule.html", f"{site}/topics/hw1.html", "--kind", "course", "--id", "db")
    assert added["links_to_held_copies"] == 3
    text = (refs.path / "db" / "text" / "schedule.md").read_text(encoding="utf-8")
    assert "[HW1 data](hw1.md#data)" in text
    assert "[HW1 again](hw1.md)" in text  # http or https, the same page; a fragment that is no heading is dropped
    assert f"[HW2]({site}/topics/hw2.html)" in text  # not held yet
    assert "[SQLite](https://sqlite.org/lang.html)" in text  # never held
    assert "[the lecture](ref:lecture-1)" in text  # held by another reference

    # A page added later: the pages already there now lead to it, and its own links lead back.
    assert refs("add", f"{site}/topics/hw2.html", "--into", "db")["links_to_held_copies"] == 2
    assert "[HW2](hw2.md)" in (refs.path / "db" / "text" / "schedule.md").read_text(encoding="utf-8")
    assert "[the schedule](schedule.md)" in (refs.path / "db" / "text" / "hw2.md").read_text(encoding="utf-8")
    into_hw1 = refs("links", "db", "hw1.md")["linked_from"]
    assert {(entry["from"]["file"], entry["to"].get("heading")) for entry in into_hw1} == {
        ("schedule.md", "HW1 > Data"), ("schedule.md", None)}
    assert [entry["ref"] for entry in refs("show", "db")["uses"]] == ["lecture-1"]

    # Read again, the page is pointed home again; once all are home, relink has nothing to do.
    assert refs("add", f"{site}/schedule.html", "--into", "db", "--replace")["links_to_held_copies"] == 4
    assert "[HW1 data](hw1.md#data)" in (refs.path / "db" / "text" / "schedule.md").read_text(encoding="utf-8")
    assert refs("relink", "db")["links_to_held_copies"] == 0


def test_a_link_can_be_put_around_words_a_page_already_has_and_is_kept(refs, tmp_path: Path):
    from test_refs import make_pdf

    folder = tmp_path / "Course"
    folder.mkdir()
    pdf = folder / "topic08.pdf"
    pdf.write_bytes(make_pdf(["Isolation levels", "JDBC PreparedStatements for HW6", "HW6 and HW6 again"]))
    (folder / "hw6.md").write_text("# HW6\n\n## Setup\n\nWe use JDBC as in Topic 8.\n", encoding="utf-8")
    ref = refs("add", str(folder), "--kind", "course", "--no-render")["ref"]
    slides = refs.path / ref / "text" / "topic08.pdf.md"

    linked = refs("link-text", ref, "topic08.pdf.md", "--page", "2", "--words", "for HW6", "--to", "hw6.md")
    assert linked["link"] == "[for HW6](hw6.md)" and linked["to"]["file"] == "hw6.md"
    meta, body = frontmatter.split(slides.read_text(encoding="utf-8"))
    assert "JDBC PreparedStatements [for HW6](hw6.md)" in body
    assert meta["links"] == [{"page": 2, "words": "for HW6", "to": "hw6.md"}]
    # The same words, again, change nothing.
    refs("link-text", ref, "topic08.pdf.md", "--page", "2", "--words", "for HW6", "--to", "hw6.md")
    assert frontmatter.split(slides.read_text(encoding="utf-8"))[1].count("](hw6.md)") == 1

    into_hw6 = refs("links", ref, "hw6.md")["linked_from"]
    assert [(entry["from"]["file"], entry["from"]["heading"], entry["line"]) for entry in into_hw6] == [
        ("topic08.pdf.md", into_hw6[0]["from"]["heading"], "JDBC PreparedStatements [for HW6](hw6.md)")]
    assert into_hw6[0]["from"]["heading"].endswith("Page 2")

    # In a file not in pages, and to a section of a page.
    refs("link-text", ref, "hw6.md", "--words", "Topic 8", "--to", "topic08.pdf.md#page-2")
    assert "[Topic 8](topic08.pdf.md#page-2)" in (refs.path / ref / "text" / "hw6.md").read_text(encoding="utf-8")
    into_slides = refs("links", ref, "topic08.pdf.md")["linked_from"]
    assert [(entry["from"]["file"], entry["to"]["heading"].split(" > ")[-1]) for entry in into_slides] == [
        ("hw6.md", "Page 2")]

    # Refused: words there twice (unless --within says which), not there, already linked; a page not given; a
    # target that lands nowhere; our own writing.
    errors = [
        ("--page", "3", "--words", "HW6", "--to", "hw6.md"),
        ("--page", "2", "--words", "for HW7", "--to", "hw6.md"),
        ("--page", "2", "--words", "HW6", "--to", "hw6.md"),
        ("--words", "Isolation", "--to", "hw6.md"),
        ("--page", "1", "--words", "Isolation", "--to", "hw9.md"),
        ("--page", "1", "--words", "Isolation", "--to", "hw6.md#grading"),
    ]
    reasons = [refs("link-text", ref, "topic08.pdf.md", *args, ok=False)["error"] for args in errors]
    assert "2 times" in reasons[0] and "0 times" in reasons[1] and "inside a link" in reasons[2]
    assert "--page" in reasons[3] and "not a text file" in reasons[4] and "has no section 'grading'" in reasons[5]
    assert "--page" in refs("link-text", ref, "hw6.md", "--page", "1", "--words", "JDBC", "--to", "hw6.md",
                            ok=False)["error"]
    refs("link-text", ref, "topic08.pdf.md", "--page", "3", "--words", "HW6", "--within", "HW6 again", "--to", "hw6.md")
    assert "HW6 and [HW6](hw6.md) again" in slides.read_text(encoding="utf-8")

    # Transcribed again, the page keeps its link if it still has the words, and says so if it does not.
    again = tmp_path / "page2.md"
    again.write_text("**JDBC** PreparedStatements for HW6\n", encoding="utf-8")
    assert refs("fix", ref, "topic08.pdf.md", str(again), "--page", "2")["links_kept"] == 1
    assert "**JDBC** PreparedStatements [for HW6](hw6.md)" in slides.read_text(encoding="utf-8")
    # Added again: the transcribed page as it was, and an untranscribed one with its link put back.
    refs("add", str(pdf), "--into", ref, "--replace", "--no-render")
    meta, body = frontmatter.split(slides.read_text(encoding="utf-8"))
    assert "[for HW6](hw6.md)" in body and "HW6 and [HW6](hw6.md) again" in body and len(meta["links"]) == 2
    other = tmp_path / "other.md"
    other.write_text("JDBC PreparedStatements\n", encoding="utf-8")
    lost = refs("fix", ref, "topic08.pdf.md", str(other), "--page", "2")["links_lost"]
    assert [(entry["words"], entry["to"]) for entry in lost] == [("for HW6", "hw6.md")]
    assert frontmatter.split(slides.read_text(encoding="utf-8"))[0]["links"] == [
        {"page": 3, "words": "HW6", "to": "hw6.md", "within": "HW6 again"}]

    # Taken away again: the words stay as they were.
    refs("link-text", ref, "topic08.pdf.md", "--page", "3", "--words", "HW6", "--to", "hw6.md", "--remove")
    meta, body = frontmatter.split(slides.read_text(encoding="utf-8"))
    assert "HW6 and HW6 again" in body and "links" not in meta
    assert refs("links", ref, "hw6.md")["linked_from"] == []


STYLE = """# How it is taught

## Lectures

Each lecture opens with a puzzle; see [the slides on joins](<text/hw1 sql.md#data>) and [the syllabus](text/syllabus.md).
Late work is handled [as the syllabus says](text/syllabus-old.md).
"""


def test_a_course_style_sits_beside_its_context_and_is_searched_linked_and_kept(refs, linked_course: str, tmp_path: Path):
    assert refs("show", linked_course)["style"] is None
    style = tmp_path / "style.md"
    style.write_text(STYLE, encoding="utf-8")
    written = refs("style", linked_course, str(style), "--based-on", "description")
    folder = refs.path / linked_course
    assert written["style"] == str(folder / "style.md") and not (folder / "text" / "style.md").exists()
    meta, body = frontmatter.split((folder / "style.md").read_text(encoding="utf-8"))
    assert meta == {"type": "reference-style", "ref": linked_course, "title": "Teaching style: Databases",
                    "content": "described", "based_on": "description", "role": "style"}
    assert "[teaching style](style.md)" in (folder / "index.md").read_text(encoding="utf-8")

    shown = refs("show", linked_course)
    assert shown["style"] == "style.md" and all(f["file"] != "style.md" for f in shown["files"])
    hit = refs("search", "lecture opens with a puzzle", "--role", "style")["results"][0]
    assert hit["locator"] == "style.md › How it is taught > Lectures" and hit["path"] == str(folder / "style.md")
    assert hit["content"] == "described" and hit["based_on"] == "description"

    # Its links are written from the reference's top, as the context's are.
    into_hw1 = refs("links", linked_course, "hw1 sql.md")["linked_from"]
    assert ("style.md", "HW1 > Data") in {(entry["from"]["file"], entry["to"].get("heading")) for entry in into_hw1}
    broken = [problem for problem in shared_check(refs, tmp_path, linked_course, "lohr-sampling")
              if problem["problem"].startswith("broken link")]
    assert len(broken) == 1 and broken[0]["file"] == "style.md" and "has no file 'syllabus-old.md'" in broken[0]["problem"]

    # Kept when the course's sources are added again, and its title kept when it is written again.
    refs("add", str(tmp_path / "Databases" / "syllabus.md"), "--into", linked_course, "--replace")
    refs("style", linked_course, str(style), "--based-on", "viewing")
    meta, _ = frontmatter.split((folder / "style.md").read_text(encoding="utf-8"))
    assert meta["title"] == "Teaching style: Databases" and meta["based_on"] == "viewing"
    assert "style.md" in refs("write", linked_course, str(style), "--name", "style.md", "--title", "x",
                              "--based-on", "description", ok=False)["error"]


def test_github_pages_and_zips_a_page_links_lead_to_the_files_held(refs, tmp_path: Path):
    repo, starter, alone = tmp_path / "main", tmp_path / "hw1", tmp_path / "hw2"
    for folder, names in ((repo, ["lab1.md", "lab2.md"]), (starter, ["README.md", "q1.md"]), (alone, ["a.md", "b.md"])):
        folder.mkdir()
        for name in names:
            (folder / name).write_text(f"# {folder.name} {name}\n\nText of {folder.name} {name}.\n", encoding="utf-8")
    notes = tmp_path / "notes.md"
    notes.write_text("# Notes\n\nNotes text.\n", encoding="utf-8")
    page = tmp_path / "page.md"
    page.write_text("# Labs\n\n[two](https://github.com/o/r/blob/main/lab2.md) "
                    "[notes](https://github.com/o/other/blob/main/notes.md) [repo](https://github.com/o/r/issues/4) "
                    "[gone](https://github.com/o/r/blob/main/lab9.md) [hw1](https://x.org/hw1.zip) "
                    "[hw2](https://x.org/hw2.zip)\n", encoding="utf-8")
    ref = refs("add", str(repo), str(starter), str(alone), str(notes), str(page), "--kind", "course", "--title", "C",
               "--source-url", f"{repo}=https://github.com/o/r", "--source-url", f"{starter}=https://x.org/hw1.zip",
               "--source-url", f"{alone}=https://x.org/hw2.zip", "--source-url",
               f"{notes}=https://raw.githubusercontent.com/o/other/refs/heads/main/notes.md")["ref"]
    text = (refs.path / ref / "text" / "page.md").read_text(encoding="utf-8")
    assert "[two](main/lab2.md)" in text and "[notes](notes.md)" in text
    assert "[hw1](hw1/README.md)" in text  # a zip's files are held: its README speaks for them
    assert "[hw2](https://x.org/hw2.zip)" in text  # no README: which file is meant is not known
    assert "(https://github.com/o/r/issues/4)" in text and "(https://github.com/o/r/blob/main/lab9.md)" in text


def test_a_link_to_a_heading_with_only_headings_under_it_lands_on_the_first(refs, tmp_path: Path):
    (tmp_path / "book.md").write_text("# B\n\nIntro.\n\n## Data types\n\n### Numbers\n\nOne, two.\n\n### Text\n\nA.\n",
                                      encoding="utf-8")
    (tmp_path / "toc.md").write_text("# Contents\n\n[types](book.md#data-types)\n", encoding="utf-8")
    ref = refs("add", str(tmp_path / "book.md"), str(tmp_path / "toc.md"), "--kind", "book", "--title", "B")["ref"]
    assert not [problem for problem in shared_check(refs, tmp_path, ref) if "broken link" in problem["problem"]]
    landing = next(entry["to"] for entry in refs("links", ref, "toc.md")["links_to"])
    assert landing["heading"] == "B > Data types > Numbers"
