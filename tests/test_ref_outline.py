"""A course's outline: its files in units, in order, with when each part happens and how graded work counts."""

import json
from datetime import date
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main


@pytest.fixture
def refs(tmp_path: Path):
    library = tmp_path / "library"

    def run(*args: str, ok: bool = True, stdin: str | None = None) -> dict:
        result = CliRunner().invoke(main, ["refs", "--library", str(library), *args], input=stdin)
        payload = json.loads(result.stdout)
        assert payload["ok"] is ok, payload
        assert result.exit_code == (0 if ok else 1)
        return payload

    run.path = library
    return run


@pytest.fixture
def course(tmp_path: Path) -> Path:
    folder = tmp_path / "DB 101"
    folder.mkdir()
    (folder / "syllabus.md").write_text("# Syllabus\n\nHomework counts for half.\n", encoding="utf-8")
    (folder / "slides.md").write_text(
        "# Lectures 1-3\n\n## Page 1\n\nWhat is a database\n\n## Page 2\n\nTables\n\n"
        "## Page 3\n\nJoins\n\n## Page 4\n\nMore joins\n", encoding="utf-8")
    (folder / "hw1.md").write_text("# HW1: Joins\n\nWrite three joins.\n", encoding="utf-8")
    (folder / "starter.md").write_text("# Starter code\n\nSELECT ...\n", encoding="utf-8")
    (folder / "worksheet.md").write_text("# Worksheet\n\nTry these.\n", encoding="utf-8")
    return folder


OUTLINE = """
units:
  - title: Course-wide
    items:
      - file: syllabus.md
  - title: Unit 1. Tables and joins
    items:
      - file: slides.md
        parts:
          - {title: What is a database, page: 1, when: week 1  Mon}
          - {title: Joins, page: 3, when: before class on Wednesday}
      - file: worksheet.md
        when: week 1 Thu
        track: Exam Prep
        optional: true
      - file: hw1.md
        assessment:
          due: [{part: Part 1, at: week 2 Fri 23:59}, {part: Part 2, at: 2025-01-24}]
          graded: true
          late: two tokens
        items:
          - file: starter.md
  - title: Review
    items:
      - file: slides.md
"""


def _added(refs, course: Path, *names: str) -> str:
    names = names or ("syllabus.md", "slides.md", "hw1.md", "starter.md", "worksheet.md")
    return refs("add", *(str(course / name) for name in names), "--kind", "course", "--id", "db101")["ref"]


def _index(refs, ref: str) -> str:
    return (refs.path / ref / "index.md").read_text(encoding="utf-8")


def test_organize_writes_units_into_the_index_and_outline_gives_them_back(refs, course: Path, tmp_path: Path):
    ref = _added(refs, course)
    assert "units" not in refs("show", ref)
    assert refs("outline", ref)["outline"] == {"units": []}

    written = refs("organize", ref, "-", stdin=OUTLINE)
    assert written["units"] == [{"title": "Course-wide", "files": 1}, {"title": "Unit 1. Tables and joins", "files": 4},
                                {"title": "Review", "files": 1}]
    assert written["unplaced"] == []

    index = _index(refs, ref)
    assert "### Unit 1. Tables and joins\n\n- [Lectures 1-3](text/slides.md)\n" in index
    assert "  - [What is a database](text/slides.md#page-1) · week 1 Mon\n" in index  # its words, spaced once
    assert "  - [Joins](text/slides.md#page-3) · before class on Wednesday\n" in index  # any words the course uses
    assert "- [Worksheet](text/worksheet.md) · week 1 Thu · optional · track Exam Prep\n" in index
    assert "- [HW1: Joins](text/hw1.md)\n  - [Starter code](text/starter.md)\n" in index
    assert "### Review\n\n- [Lectures 1-3](text/slides.md)" in index  # a file may be listed again

    hw = frontmatter.split((refs.path / ref / "text" / "hw1.md").read_text(encoding="utf-8"))[0]
    assert hw["assessment"]["late"] == "two tokens"  # kept as given: what it may say is the library's to decide

    shown = refs("show", ref)
    assert shown["units"][1] == {"title": "Unit 1. Tables and joins", "files": 4}
    assert [f["file"] for f in shown["files"]] == ["syllabus.md", "slides.md", "worksheet.md", "hw1.md", "starter.md"]

    back = refs("outline", ref)["outline"]
    hw1 = back["units"][1]["items"][2]
    assert hw1["file"] == "hw1.md" and "title" not in hw1  # its own title, not a label
    assert hw1["items"] == [{"file": "starter.md"}] and hw1["assessment"]["graded"] is True

    # What outline gives, organize takes, and nothing changes.
    again = tmp_path / "again.json"
    again.write_text(json.dumps(back), encoding="utf-8")
    refs("organize", ref, str(again))
    assert _index(refs, ref) == index
    assert refs("outline", ref)["outline"] == back


def test_a_folder_goes_with_the_file_placed_for_it(refs, course: Path):
    (course / "src0").mkdir()
    (course / "src0.md").write_text("# Source code 0\n\nThe lecture's files.\n", encoding="utf-8")
    (course / "src0" / "select.sql").write_text("SELECT * FROM t;\n", encoding="utf-8")
    (course / "src0" / "where.sql").write_text("SELECT * FROM t WHERE x;\n", encoding="utf-8")
    ref = _added(refs, course, "syllabus.md", "src0.md", "src0")
    files = [f["file"] for f in refs("show", ref)["files"]]
    assert "src0/select.sql.md" in files

    written = refs("organize", ref, "-", stdin="units: [{title: Week 0, items: [{file: src0.md}, {file: syllabus.md}]}]")
    assert written["unplaced"] == []
    assert "- [Source code 0](text/src0.md)\n  - [select.sql](text/src0/select.sql.md)\n" in _index(refs, ref)
    assert refs("outline", ref)["outline"]["units"][0]["items"][0] == {"file": "src0.md"}  # the folder rule, not a list


def test_adding_again_keeps_units_and_assessments_and_new_files_are_not_placed(refs, course: Path):
    ref = _added(refs, course)
    refs("organize", ref, "-", stdin=OUTLINE)
    (course / "hw1.md").write_text("# HW1: Joins\n\nWrite four joins.\n", encoding="utf-8")
    (course / "exam.md").write_text("# Final exam\n\nThree questions.\n", encoding="utf-8")
    refs("add", str(course / "hw1.md"), str(course / "exam.md"), "--into", ref, "--replace")

    index = _index(refs, ref)
    assert "- [HW1: Joins](text/hw1.md)\n  - [Starter code](text/starter.md)\n" in index
    assert index.rstrip().endswith("### Not placed\n\n- [Final exam](text/exam.md)")
    hw = frontmatter.split((refs.path / ref / "text" / "hw1.md").read_text(encoding="utf-8"))
    assert "four joins" in hw[1] and hw[0]["assessment"]["graded"] is True
    assert refs("outline", ref)["unplaced"] == ["exam.md"]
    assert refs("show", ref)["unplaced"] == ["exam.md"]


def test_a_file_taken_away_leaves_its_unit_and_its_items_move_up(refs, course: Path):
    ref = _added(refs, course)
    refs("write", ref, "-", "--name", "missing-sheet.md", "--title", "Missing: sheet", "--based-on", "description",
         stdin="Not public.\n")
    outline = {"units": [{"title": "Unit 1", "items": [
        {"file": "missing-sheet.md", "items": [{"file": "starter.md"}]}, {"file": "hw1.md"}]}]}
    refs("organize", ref, "-", stdin=json.dumps(outline))
    assert "- [Missing: sheet](text/missing-sheet.md)\n  - [Starter code](text/starter.md)\n" in _index(refs, ref)
    refs("drop", ref, "missing-sheet.md")
    index = _index(refs, ref)
    assert "missing-sheet" not in index
    assert "### Unit 1\n\n- [Starter code](text/starter.md)\n- [HW1: Joins](text/hw1.md)\n" in index


def test_a_wrong_outline_is_refused_whole_with_every_problem(refs, course: Path):
    ref = _added(refs, course)
    before = _index(refs, ref)
    bad = """
start: 2025-01-06
units:
  - title: Unit 1
    items:
      - file: slides.md
        parts: [{title: Late, page: 9}, {page: 2}]
      - file: nowhere.md
      - file: hw1.md
        when: week 1 · Tue
        optional: maybe
        assessment: due Friday
      - file: worksheet.md
        assessment: {graded: true}
  - title: Unit 1
    items:
      - file: worksheet.md
        assessment: {graded: false}
  - title: Not placed
"""
    error = refs("organize", ref, "-", stdin=bad, ok=False)["error"]
    for words in ("unknown keys at the top: start", "has no page 9", "give the part a title",
                  "nowhere.md): not a text file", "must be some words without", "optional is true or false",
                  "assessment is a mapping", "already called 'Unit 1'", "assessment is already given",
                  "tool's own heading"):
        assert words in error, words
    assert _index(refs, ref) == before
    assert refs("organize", ref, "-", stdin="units: [", ok=False)["error"].startswith("the outline is not valid")


def test_a_reference_never_organized_keeps_its_flat_list(refs, course: Path):
    ref = _added(refs, course)
    index = _index(refs, ref)
    assert "###" not in index and "- [Syllabus](text/syllabus.md)" in index
    outline = refs("outline", ref)
    assert outline["unplaced"] == ["syllabus.md", "slides.md", "hw1.md", "starter.md", "worksheet.md"]


TOPICS = """
units:
  - title: Course-wide
    items:
      - file: syllabus.md
  - title: Unit 1. Tables and joins
    topics: [relational model, Joins]
    items:
      - file: slides.md
        parts:
          - {title: What is a database, page: 1, when: 2025-01-06}
          - {title: Joins, page: 3, when: 2025-01-15 10:30, topics: [outer joins]}
      - file: hw1.md
        when: week 2 Wed
        assessment:
          due: [{part: Part 1, at: 2025-01-19 23:59}, {part: Part 2, at: 2025-01-20}]
          graded: true
        items:
          - file: starter.md
            topics: [sql]
  - title: Review
    items:
      - file: worksheet.md
        when: before term
        topics: [joins]
"""


def test_topics_are_kept_in_the_index_and_given_back_exactly(refs, course: Path, tmp_path: Path):
    ref = _added(refs, course)
    refs("organize", ref, "-", stdin=OUTLINE)
    plain = _index(refs, ref)
    refs("organize", ref, "-", stdin=TOPICS)
    index = _index(refs, ref)
    assert "### Unit 1. Tables and joins\n\nTopics: relational model, Joins\n\n- [Lectures 1-3](text/slides.md)\n" in index
    assert "  - [Joins](text/slides.md#page-3) · 2025-01-15 10:30 · topics: outer joins\n" in index
    assert "- [HW1: Joins](text/hw1.md) · week 2 Wed\n  - [Starter code](text/starter.md) · topics: sql\n" in index

    back = refs("outline", ref)["outline"]
    assert back["units"][1]["topics"] == ["relational model", "Joins"]
    assert back["units"][1]["items"][0]["parts"][1]["topics"] == ["outer joins"]
    assert back["units"][1]["items"][1]["items"] == [{"file": "starter.md", "topics": ["sql"]}]
    again = tmp_path / "again.json"
    again.write_text(json.dumps(back), encoding="utf-8")
    refs("organize", ref, str(again))
    assert _index(refs, ref) == index and refs("outline", ref)["outline"] == back

    refs("organize", ref, "-", stdin=OUTLINE)  # topics taken away again: the index is as it was without them
    assert _index(refs, ref) == plain

    bad = TOPICS.replace("topics: [sql]", "topics: sql").replace("[outer joins]", "['outer, joins']")
    bad = bad.replace("when: before term", "when: 'topics: joins'")
    error = refs("organize", ref, "-", stdin=bad, ok=False)["error"]
    for words in ("topics is a list", "topic 'outer, joins' must be some words", "a when cannot start with 'topics:'"):
        assert words in error, words


def test_a_when_gives_its_week_from_the_first_day_and_the_week_is_never_stored(refs, course: Path, tmp_path: Path):
    ref = _added(refs, course)
    refs("organize", ref, "-", stdin=TOPICS)

    def unit1() -> dict:
        return refs("outline", ref)["outline"]["units"][1]

    parts = unit1()["items"][0]["parts"]
    assert "week" not in parts[0] and "week" not in parts[1]  # a date, but the course has no first day
    assert unit1()["items"][1]["week"] == 2  # "week 2 Wed" is week 2 either way
    assert all("week" not in due for due in unit1()["items"][1]["assessment"]["due"])

    refs("meta", ref, "starts=2025-01-07")  # a Tuesday: its week, Monday 6 to Sunday 12, is week 1
    unit = unit1()
    assert [part["week"] for part in unit["items"][0]["parts"]] == [1, 2]
    assert unit["items"][1]["assessment"]["due"] == [{"part": "Part 1", "at": "2025-01-19 23:59", "week": 2},
                                                     {"part": "Part 2", "at": "2025-01-20", "week": 3}]
    assert "week" not in refs("outline", ref)["outline"]["units"][2]["items"][0]  # "before term" names no week

    again = tmp_path / "again.json"
    again.write_text(json.dumps(refs("outline", ref)["outline"]), encoding="utf-8")
    refs("organize", ref, str(again))
    hw = frontmatter.split((refs.path / ref / "text" / "hw1.md").read_text(encoding="utf-8"))[0]
    assert all("week" not in due for due in hw["assessment"]["due"])  # derived each time, never stored
    assert "week" not in _index(refs, ref).replace("week 2 Wed", "")


def test_topics_lists_the_words_in_use_and_where_each_course_teaches_one(refs, course: Path, tmp_path: Path):
    ref = _added(refs, course)
    refs("organize", ref, "-", stdin=TOPICS)
    refs("meta", ref, "starts=2025-01-06", "level=undergraduate")
    other = tmp_path / "Other"
    other.mkdir()
    (other / "notes.md").write_text("# Notes\n\nSome notes.\n", encoding="utf-8")
    refs("add", str(other / "notes.md"), "--kind", "course", "--id", "tagless")
    refs("organize", "tagless", "-", stdin="units: [{title: Week 1, items: [{file: notes.md}]}]")
    refs("add", str(other / "notes.md"), "--kind", "course", "--id", "loose")

    vocabulary = refs("topics")
    assert vocabulary["refs"] == 3
    assert [word["topic"] for word in vocabulary["topics"]] == ["Joins", "outer joins", "relational model", "sql"]
    assert vocabulary["topics"][0] == {"topic": "Joins", "count": 2, "refs": [ref]}  # Joins and joins are one
    assert vocabulary["without_topics"] == ["tagless"] and vocabulary["not_organized"] == ["loose"]

    found = refs("topics", "--topic", "JOINS")
    assert found["topic"] == "JOINS"
    missing = {entry["ref"]: entry["missing"] for entry in found["refs"] if "missing" in entry}
    assert missing == {"loose": "not organized into units", "tagless": "its outline names no topics"}
    [course_entry] = [entry for entry in found["refs"] if entry["ref"] == ref]
    assert course_entry["path"] == str(refs.path / ref)
    first, review = course_entry["units"]
    assert first["unit"] == "Unit 1. Tables and joins" and first["on"] == "unit"
    assert first["files"][:2] == [{"file": "text/slides.md", "title": "Lectures 1-3"},
                                  {"file": "text/slides.md", "title": "What is a database", "page": 1,
                                   "when": "2025-01-06", "week": 1}]
    assert {"file": "text/starter.md", "title": "Starter code"} in first["files"]
    assert first["graded"] == [{"file": "text/hw1.md", "title": "HW1: Joins", "assessment": {
        "due": [{"part": "Part 1", "at": "2025-01-19 23:59", "week": 2}, {"part": "Part 2", "at": "2025-01-20", "week": 3}],
        "graded": True}}]
    assert review == {"unit": "Review", "on": "items",
                      "files": [{"file": "text/worksheet.md", "title": "Worksheet", "when": "before term"}]}

    outer = refs("topics", "--topic", "outer joins", "--ref", ref)["refs"][0]["units"][0]
    assert outer["on"] == "items" and outer["files"] == [
        {"file": "text/slides.md", "title": "Joins", "page": 3, "when": "2025-01-15 10:30", "week": 2}]
    sql = refs("topics", "--topic", "sql", "--where", "level=undergraduate")["refs"]
    assert [entry["ref"] for entry in sql] == [ref] and sql[0]["units"][0]["files"][0]["file"] == "text/starter.md"
    assert refs("topics", "--topic", "views", "--ref", ref)["refs"] == [
        {"ref": ref, "title": refs("show", ref)["title"], "missing": "its outline does not name this topic"}]


def test_a_whole_number_or_date_detail_is_kept_as_one_and_a_code_as_written(refs, course: Path):
    ref = _added(refs, course)
    refs("meta", ref, "weeks=10", "starts=2025-01-06", "code=18.10", "year=2025")
    meta = frontmatter.split((refs.path / ref / "context.md").read_text(encoding="utf-8"))[0]
    assert meta["weeks"] == 10 and meta["year"] == 2025 and meta["code"] == "18.10"
    assert meta["starts"] == date(2025, 1, 6)
    assert refs("list", "--where", "weeks=10")["references"] and refs("list", "--where", "starts=2025-01-06")["references"]
