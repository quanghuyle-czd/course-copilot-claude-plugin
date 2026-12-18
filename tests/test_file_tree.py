"""A reference reads well as files: decks list their slides, files can be renamed with their links, dropped, and
a packet of code can hold a README of our own."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main
from course_copilot.refs.store import CONTENTS_START, deck_contents, outline_moments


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


@pytest.fixture
def course(tmp_path: Path) -> Path:
    folder = tmp_path / "course"
    (folder / "pset").mkdir(parents=True)
    (folder / "home.md").write_text("# Home\n\nSee [the problem](dont-panic-2.md) and [its part](<dont-panic-2.md#hints>).\n",
                                    encoding="utf-8")
    (folder / "dont-panic-2.md").write_text("# Don't Panic\n\nThe Python version.\n\n## Hints\n\nUse sqlite3.\n",
                                           encoding="utf-8")
    (folder / "pset" / "hack.py").write_text("# TODO: write the hack\nprint('hello')\n", encoding="utf-8")
    return folder


def test_a_deck_lists_its_slides_once_each_at_the_top():
    body = ("## Page 1\n\n**Joins**\n\n## Page 2\n\n**Outer Joins**\n\n_An earlier build of the slide completed on page 3 "
            "(build 1 of 2)._\n\n## Page 3\n\n**Outer Joins**\n\nLEFT JOIN keeps every row.\n\n## Page 4\n\n**Outer Joins**\n\n"
            "More.\n\n## Page 5\n\n_No text on this page: it is a picture. See the original._\n")
    listed = deck_contents(body)
    block = listed.split("<!-- /slides -->")[0]
    assert listed.startswith(CONTENTS_START) and "- [p. 1](#page-1) Joins" in block
    assert "- [pp. 3-4](#page-3) Outer Joins" in block and "#page-2)" not in block and "(a picture)" in block
    assert deck_contents(listed) == listed


def test_renaming_a_file_moves_every_link_to_it(refs, course: Path, tmp_path: Path):
    ref = refs("add", str(course), "--kind", "course", "--title", "Course")["ref"]
    refs("link-text", ref, "home.md", "--words", "Home", "--to", "dont-panic-2.md")
    other = tmp_path / "notes.md"
    other.write_text("# Notes\n\nCompare [the Python version](ref:%s#dont-panic-2.md/hints).\n" % ref, encoding="utf-8")
    elsewhere = refs("add", str(other), "--kind", "other", "--title", "Notes")["ref"]
    renamed = refs("rename", ref, "dont-panic-2.md", "dont-panic-python.md", "--title", "Don't Panic (Python)")
    assert renamed["to"] == "text/dont-panic-python.md"
    home = (refs.path / ref / "text" / "home.md").read_text(encoding="utf-8")
    assert "dont-panic-2.md" not in home and "(dont-panic-python.md)" in home and "dont-panic-python.md#hints" in home
    assert "ref:%s#dont-panic-python.md/hints" % ref in (refs.path / elsewhere / "text" / "notes.md").read_text(encoding="utf-8")
    titles = {entry["file"]: entry.get("title") for entry in refs("show", ref)["files"]}
    assert titles.get("dont-panic-python.md") == "Don't Panic (Python)" and "dont-panic-2.md" not in titles
    assert all("problem" not in link["to"] for link in refs("links", ref)["links_to"])


def test_a_source_file_is_dropped_only_once_nothing_links_to_it(refs, course: Path):
    ref = refs("add", str(course), "--kind", "course", "--title", "Course")["ref"]
    refused = refs("drop", ref, "dont-panic-2.md", "--source", ok=False)["error"]
    assert "linked from" in refused and "home.md" in refused
    assert "made from the source" in refs("drop", ref, "pset/hack.py.md", ok=False)["error"]
    dropped = refs("drop", ref, "pset/hack.py.md", "--source")
    assert dropped["removed"] == ["raw/pset/hack.py"]
    assert not (refs.path / ref / "raw" / "pset" / "hack.py").exists()


def test_a_packet_of_code_can_hold_a_readme_of_our_own(refs, course: Path, tmp_path: Path):
    ref = refs("add", str(course), "--kind", "course", "--title", "Course")["ref"]
    readme = tmp_path / "readme.md"
    readme.write_text("# The hack\n\nOne file, hack.py, where students write the hack.\n", encoding="utf-8")
    written = refs("write", ref, str(readme), "--name", "pset/README.md", "--title", "The hack: what is in it",
                   "--based-on", "viewing", "--role", "assignment")
    assert written["path"].endswith("text/pset/README.md")
    assert "already has" in refs("write", ref, str(readme), "--name", "nowhere/README.md", "--title", "x",
                                 "--based-on", "viewing", ok=False)["error"]


def test_dropping_a_source_file_puts_its_address_back_on_the_source_pages_that_linked_it(refs, tmp_path: Path):
    folder = tmp_path / "c"
    folder.mkdir()
    (folder / "lecture0.txt").write_text("Hello, welcome. This is the lecture's transcript, said aloud.\n" * 3, encoding="utf-8")
    (folder / "week-0.md").write_text("# Week 0\n\n[Transcript](lecture0.txt.md)\n", encoding="utf-8")
    ref = refs("add", str(folder / "lecture0.txt"), str(folder / "week-0.md"), "--kind", "course", "--title", "C",
               "--source-url", f"{folder / 'lecture0.txt'}=https://cdn.example.edu/lecture0.txt")["ref"]
    dropped = refs("drop", ref, "lecture0.txt.md", "--source")
    assert any("now leads to https://cdn.example.edu/lecture0.txt" in line for line in dropped["removed"])
    assert "](https://cdn.example.edu/lecture0.txt)" in (refs.path / ref / "text" / "week-0.md").read_text(encoding="utf-8")



OUTLINE = """- [00:00](#00-00) Joins, slides [pp. 1-2](<joins.pdf.md#page-1>)
- [05:10](<#05-10>) Outer joins, slides [p. 3](joins.pdf.md#page-3)
- [09:00](#09-00) Questions"""


def test_a_deck_lists_the_lecture_moments_that_show_each_slide():
    moments = outline_moments([("lecture-1-video.md", "Lecture 1: Joins", OUTLINE)])
    first, outer = ("Lecture 1, 00:00", "lecture-1-video.md#00-00"), ("Lecture 1, 05:10", "lecture-1-video.md#05-10")
    assert moments == {"joins.pdf.md": {1: [first], 2: [first], 3: [outer]}}
    # A video in a folder links a deck beside it by its path from there, and the deck links back the same way.
    assert outline_moments([("videos/lecture-1.md", "Lecture 1", "- [00:00](#00-00) Joins, slides "
                                                                  "[p. 1](../joins.pdf.md#page-1)")]) == \
        {"joins.pdf.md": {1: [("Lecture 1, 00:00", "videos/lecture-1.md#00-00")]}}
    body = ("## Page 1\n\n**Joins**\n\n## Page 2\n\n**Outer Joins**\n\n_An earlier build of the slide completed on "
            "page 3 (build 1 of 2)._\n\n## Page 3\n\n**Outer Joins**\n\nLEFT JOIN.\n\n## Page 4\n\n**Summary**\n")
    listed = deck_contents(body, moments["joins.pdf.md"])
    block = listed.split("<!-- /slides -->")[0]
    assert "- [p. 1](#page-1) Joins \u00b7 [Lecture 1, 00:00](<lecture-1-video.md#00-00>)\n" in block
    # The earlier build's moment goes to the slide it builds up to, before the finished slide's own.
    assert ("- [p. 3](#page-3) Outer Joins \u00b7 [Lecture 1, 00:00](<lecture-1-video.md#00-00>); "
            "[Lecture 1, 05:10](<lecture-1-video.md#05-10>)\n") in block
    assert "- [p. 4](#page-4) Summary\n" in block
    assert deck_contents(listed, moments["joins.pdf.md"]) == listed
    assert "Lecture 1" not in deck_contents(listed)  # taken away with the outline


def test_a_lecture_video_is_a_file_of_its_course_and_its_outline_shows_in_the_decks(refs, tmp_path: Path):
    from test_refs import make_pdf  # tests/ is on the path

    folder = tmp_path / "joins"
    folder.mkdir()
    (folder / "joins.pdf").write_bytes(make_pdf(["Joins", "Outer Joins", "Summary"]))
    course = refs("add", str(folder / "joins.pdf"), "--kind", "course", "--id", "joins-course", "--title", "Joins")["ref"]
    captions = tmp_path / "captions.txt"
    captions.write_text("00:00 Welcome\n05:10 Outer joins now\n09:00 Questions\n", encoding="utf-8")
    url = "https://www.youtube.com/watch?v=abc"
    assert "--url" in refs("transcript", course, str(captions), "--name", "lecture-1-video.md", "--title", "Lecture 1",
                           ok=False)["error"]
    added = refs("transcript", course, str(captions), "--name", "lecture-1-video.md", "--url", url,
                 "--title", "Lecture 1: Joins")
    assert added["role"] == "video" and "summarize" in added["next_step"]
    video = refs.path / course / "text" / "lecture-1-video.md"
    meta, body = frontmatter.split(video.read_text(encoding="utf-8"))
    assert (meta["role"], meta["url"], meta["title"]) == ("video", url, "Lecture 1: Joins")
    assert "## 05:10" in body and "t=310s" in body
    files = {entry["file"]: entry for entry in refs("show", course)["files"]}
    assert files["lecture-1-video.md"]["role"] == "video"

    outline = tmp_path / "outline.md"
    outline.write_text(OUTLINE, encoding="utf-8")
    written = refs("summarize", course, "lecture-1-video.md", str(outline))
    assert written["decks"] == ["text/joins.pdf.md"]
    body = video.read_text(encoding="utf-8")
    assert body.index("## Outline") < body.index("## 00:00") and "## Code" not in body
    deck = refs.path / course / "text" / "joins.pdf.md"
    assert "[Lecture 1, 05:10](<lecture-1-video.md#05-10>)" in deck.read_text(encoding="utf-8")
    assert all(link.get("problem") is None for link in refs("links", course, "joins.pdf.md")["links_to"])

    # The outline stays when the transcript comes in again; changing it moves the moments.
    refs("transcript", course, str(captions), "--name", "lecture-1-video.md", "--url", url, "--title", "Lecture 1: Joins")
    assert "## Outline" in video.read_text(encoding="utf-8")
    outline.write_text(OUTLINE.replace("[p. 3](joins.pdf.md#page-3)", "[p. 2](joins.pdf.md#page-2)"), encoding="utf-8")
    refs("summarize", course, "lecture-1-video.md", str(outline))
    listed = deck.read_text(encoding="utf-8")
    assert "- [p. 3](#page-3) Summary\n" in listed and "05-10>)\n- [p. 3]" in listed

    # Shared, check finds a list that has fallen behind its outline, and --fix brings it up to date.
    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    run("refs", "--library", str(refs.path), "share", course, "--path", str(checkout))
    assert run("refs", "check", "--path", str(checkout))["problems"] == []
    shared = checkout / "courses" / course / "text"
    shared_deck = shared / "joins.pdf.md"
    shared_deck.write_text(shared_deck.read_text(encoding="utf-8").replace("; [Lecture 1, 05:10](<lecture-1-video.md#05-10>)", ""),
                           encoding="utf-8")
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    assert [Path(problem["path"]).name for problem in problems] == ["joins.pdf.md"]
    run("refs", "check", "--fix", "--path", str(checkout))
    assert run("refs", "check", "--path", str(checkout))["problems"] == []
    assert "Lecture 1, 05:10" in shared_deck.read_text(encoding="utf-8")
