"""What makes a reference course structured: details to filter on, file roles, its own order, and its parts."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main
from course_copilot.refs.parse import _page_title


@pytest.fixture
def refs(tmp_path: Path):
    library = tmp_path / "library"

    def run(*args: str, ok: bool = True) -> dict:
        result = CliRunner().invoke(main, ["refs", "--library", str(library), *args])
        payload = json.loads(result.stdout)
        assert payload["ok"] is ok, payload
        assert result.exit_code == (0 if ok else 1)
        return payload

    run.path = library
    return run


@pytest.fixture
def course(tmp_path: Path) -> Path:
    """A course whose files sort alphabetically in a different order from the one it is taught in."""
    folder = tmp_path / "Stats 101"
    folder.mkdir()
    (folder / "b-intro.md").write_text("# Introduction\n\nWhat statistics is for.\n", encoding="utf-8")
    (folder / "a-sampling.md").write_text("# Sampling\n\nHow to draw a random sample.\n", encoding="utf-8")
    (folder / "c-outline.md").write_text("# Course outline\n\n## Grading\n\nHomework counts for half.\n",
                                         encoding="utf-8")
    return folder


def test_details_are_recorded_and_filter_list_and_search(refs, course: Path):
    added = refs("add", str(course), "--kind", "course", "--meta", "institution=Example University",
                 "--meta", "level=undergraduate", "--meta", "subject=[statistics, probability]", "--meta", "year=2022",
                 "--meta", "code=18.10")
    shown = refs("show", added["ref"])
    assert shown["details"].pop("code") == "18.10"  # kept as written, not read as the number 18.1
    assert shown["details"] == {"institution": "Example University", "level": "undergraduate",
                                "subject": ["statistics", "probability"], "year": 2022}
    meta, _ = frontmatter.split((refs.path / added["ref"] / "context.md").read_text(encoding="utf-8"))
    assert meta["level"] == "undergraduate"  # stored in the file, where a person can read and edit it

    assert [ref["ref"] for ref in refs("list", "--where", "level=Undergraduate")["references"]] == [added["ref"]]
    assert refs("list", "--where", "level=graduate")["references"] == []
    assert refs("search", "random sample", "--where", "subject=probability", "--where", "year=2022")["results"]
    assert refs("search", "random sample", "--where", "subject=biology")["results"] == []

    changed = refs("meta", added["ref"], "level=graduate", "year=", "code=")
    assert changed["details"] == {"institution": "Example University", "level": "graduate",
                                  "subject": ["statistics", "probability"]}
    assert refs("list", "--where", "level=graduate")["references"]
    assert "set by the tool" in refs("meta", added["ref"], "title=Other", ok=False)["error"]
    assert "set by the tool" in refs("add", str(course), "--kind", "course", "--id", "x", "--meta", "kind=book",
                                     ok=False)["error"]


def test_meta_corrects_or_removes_an_author(refs, course: Path):
    ref = refs("add", str(course), "--kind", "course", "--author", "Site Builder")["ref"]
    context = refs.path / ref / "context.md"
    before, body = frontmatter.split(context.read_text(encoding="utf-8"))

    assert refs("meta", ref, "author=A. Lecturer, B. Lecturer")["author"] == "A. Lecturer, B. Lecturer"
    assert refs("meta", ref)["author"] == "A. Lecturer, B. Lecturer"
    assert refs("search", "Lecturer", "--ref", ref)["results"]  # the catalogue entry follows
    assert "one line of text" in refs("meta", ref, "author=[A. Lecturer, B. Lecturer]", ok=False)["error"]

    assert refs("meta", ref, "author=")["author"] is None
    after, same = frontmatter.split(context.read_text(encoding="utf-8"))
    assert "author" not in after and same == body
    assert after == {key: value for key, value in before.items() if key != "author"}
    assert refs("search", "Lecturer", "--ref", ref)["results"] == []


def test_a_detail_written_as_a_mapping_is_kept_as_one_and_filters_by_key(refs, course: Path):
    ref = refs("add", str(course), "--kind", "course", "--meta", "grading={homework: 50, final: 50}")["ref"]
    assert refs("show", ref)["details"]["grading"] == {"homework": 50, "final": 50}
    changed = refs("meta", ref, "grading={Homework: 40, midterm: 20, final: 40, note: 18.10, parts: [a, b]}")
    grading = {"Homework": 40, "midterm": 20, "final": 40, "note": "18.10", "parts": ["a", "b"]}
    assert changed["details"]["grading"] == grading  # whole numbers as numbers, the rest as written
    meta, _ = frontmatter.split((refs.path / ref / "context.md").read_text(encoding="utf-8"))
    assert meta["grading"] == grading  # a mapping in the metadata block, not a quoted string
    assert refs("meta", ref)["details"]["grading"] == grading

    def found(*where: str) -> list[str]:
        return [entry["ref"] for entry in refs("list", *(f"--where={each}" for each in where))["references"]]

    assert found("grading=homework") == [ref]  # the key is there, ignoring case
    assert found("grading.homework=40", "grading.final=40") == [ref]
    assert found("grading.parts=b") == [ref]
    assert found("grading=project") == [] and found("grading.homework=50") == []
    assert refs("search", "random sample", "--where", "grading.midterm=20")["results"]

    assert "mapping" in refs("meta", ref, "grading={homework: {a: 1}}", ok=False)["error"]
    assert "mapping" in refs("meta", ref, "grading={homework: }", ok=False)["error"]
    assert "grading" not in refs("meta", ref, "grading=").get("details", {})
    assert found("grading=homework") == []


def test_roles_label_files_and_narrow_a_search(refs, course: Path):
    ref = refs("add", str(course), "--kind", "course", "--role", "lecture")["ref"]
    files = {entry["file"]: entry for entry in refs("show", ref)["files"]}
    assert {entry["role"] for entry in files.values()} == {"lecture"}

    labelled = refs("role", ref, "c-outline.md", "--as", "syllabus")
    assert {entry["file"]: entry.get("role") for entry in labelled["files"]}["c-outline.md"] == "syllabus"
    hits = refs("search", "syllabus grading")["results"]  # "syllabus" is only the file's role
    assert hits[0]["locator"].startswith("c-outline.md") and hits[0]["role"] == "syllabus"
    assert refs("search", "homework", "--role", "lecture")["results"] == []
    assert refs("search", "homework", "--role", "syllabus")["results"][0]["role"] == "syllabus"

    refs("role", ref, "c-outline.md", "--clear")
    assert "role" not in {entry["file"]: entry for entry in refs("show", ref)["files"]}["c-outline.md"]
    assert "not a text file" in refs("role", ref, "nope.md", "--as", "exam", ok=False)["error"]
    assert "usable role" in refs("role", ref, "a-sampling.md", "--as", "Big Exam", ok=False)["error"]


def test_the_contents_list_sets_the_order(refs, course: Path):
    ref = refs("add", str(course), "--kind", "course")["ref"]
    index = refs.path / ref / "index.md"
    text = index.read_text(encoding="utf-8")
    lines = text.splitlines()
    listed = [line for line in lines if line.startswith("- [")]
    order = {"Introduction": 0, "Sampling": 1, "Course outline": 2}
    taught = sorted(listed, key=lambda line: order[line[3:line.index("]")]])
    start = lines.index(listed[0])
    index.write_text("\n".join(lines[:start] + taught + lines[start + len(listed):]) + "\n", encoding="utf-8")
    refs("reindex")

    shown = refs("show", ref)
    assert [entry["file"] for entry in shown["files"]] == ["b-intro.md", "a-sampling.md", "c-outline.md"]
    first = shown["sections"][0]
    assert first["locator"].startswith("b-intro.md")
    assert refs("get", refs("get", first["section"])["next"])["locator"].startswith("a-sampling.md")


def test_parts_belong_to_a_course(refs, course: Path, tmp_path: Path):
    ref = refs("add", str(course), "--kind", "course")["ref"]
    notes = tmp_path / "notes.md"
    notes.write_text("## Summary\n\nLecture 1 on video.\n", encoding="utf-8")
    assert "Add the course first" in refs("link", "https://example.org/v1", "--kind", "video", "--title", "Lecture 1",
                                          "--part-of", "nope", ok=False)["error"]
    video = refs("link", "https://example.org/v1", "--kind", "video", "--title", "Lecture 1", "--part-of", ref,
                 "--based-on", "description", "--notes", str(notes))["ref"]

    assert refs("show", ref)["parts"] == [video]
    assert refs("show", video)["part_of"] == ref
    assert [entry["ref"] for entry in refs("list", "--where", f"part_of={ref}")["references"]] == [video]
    refs("meta", video, "part_of=")
    assert "parts" not in refs("show", ref)
    assert "another reference" in refs("meta", ref, f"part_of={ref}", ok=False)["error"]


@pytest.mark.parametrize("raw, title", [
    ("Syllabus | Introduction to Probability | Mathematics", "Syllabus"),
    ("Sampling - Part 2", "Sampling - Part 2"),
    (" | Home", " | Home"),
    (None, None),
])
def test_page_titles_lose_the_site_name(raw, title):
    assert _page_title(raw) == title
