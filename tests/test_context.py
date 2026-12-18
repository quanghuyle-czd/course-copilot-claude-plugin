"""A reference's context.md holds what it is and what to know about it; index.md only lists it."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main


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
    folder = tmp_path / "Databases"
    folder.mkdir()
    (folder / "syllabus.md").write_text("# Syllabus\n\nLate days: four.\n", encoding="utf-8")
    (folder / "hw1.md").write_text("# HW1\n\nUse the flights data.\n", encoding="utf-8")
    return folder


def old_layout(folder: Path) -> None:
    """Rewrite a reference the way versions before context.md left it: metadata in index.md, notes in text/."""
    context = folder / "context.md"
    meta, body = frontmatter.split(context.read_text(encoding="utf-8"))
    meta = {key: value for key, value in meta.items() if key not in ("content", "based_on")}
    index = (folder / "index.md").read_text(encoding="utf-8")
    listing = index[index.index("## Contents"):]
    (folder / "index.md").write_text(frontmatter.join(meta, f"# {meta['title']}\n\n{listing}\n- [Notes](text/notes.md)\n"),
                                     encoding="utf-8")
    (folder / "text" / "notes.md").write_text(frontmatter.join(
        {"type": "reference-text", "ref": meta["id"], "title": "Notes", "content": "described",
         "based_on": "description", "index": "../index.md"},
        "# Profile\n\nStart with [the syllabus](syllabus.md); see [home](../index.md) and [elsewhere](https://x.org/a.md).\n"),
        encoding="utf-8")
    context.unlink()


def test_context_holds_the_metadata_and_the_summary_and_index_only_lists(refs, course: Path, tmp_path: Path):
    ref = refs("add", str(course), "--kind", "course", "--meta", "level=undergraduate")["ref"]
    profile = tmp_path / "profile.md"
    profile.write_text("# Profile\n\nRead [HW1](text/hw1.md) after [the syllabus](text/syllabus.md).\n", encoding="utf-8")
    refs("notes", ref, str(profile), "--based-on", "description")

    folder = refs.path / ref
    meta, body = frontmatter.split((folder / "context.md").read_text(encoding="utf-8"))
    assert (meta["type"], meta["id"], meta["level"], meta["content"], meta["based_on"]) == (
        "reference", ref, "undergraduate", "described", "description")
    assert body.lstrip().startswith("# Profile")
    index_meta, listing = frontmatter.split((folder / "index.md").read_text(encoding="utf-8"))
    assert index_meta == {"type": "reference-index", "ref": ref}
    assert "(context.md)" in listing and "(text/hw1.md)" in listing and "level" not in listing

    shown = refs("show", ref)
    assert shown["context"] == "context.md" and "context.md" not in [f["file"] for f in shown["files"]]
    assert refs("search", "after the syllabus", "--ref", ref)["results"][0]["locator"].startswith("context.md")
    landings = {entry["to"].get("file") for entry in refs("links", ref)["links_to"]}
    assert landings == {"hw1.md", "syllabus.md"}

    # A detail changed by command lands in context.md and leaves the summary alone; index.md follows the title.
    refs("meta", ref, "term=Winter 2025")
    meta, body = frontmatter.split((folder / "context.md").read_text(encoding="utf-8"))
    assert meta["term"] == "Winter 2025" and body.lstrip().startswith("# Profile")


def test_our_own_files_are_written_into_a_reference(refs, course: Path, tmp_path: Path):
    ref = refs("add", str(course), "--kind", "course")["ref"]
    record = tmp_path / "gone.md"
    record.write_text("# Old exams\n\nBehind a sign-in; linked from [the syllabus](syllabus.md).\n", encoding="utf-8")
    written = refs("write", ref, str(record), "--name", "missing-old-exams.md", "--title", "Missing: old exams",
                   "--based-on", "description", "--role", "missing", "--url", "https://example.edu/exams",
                   "--meta", "access=sign-in")
    meta, _ = frontmatter.split(Path(written["path"]).read_text(encoding="utf-8"))
    assert (meta["content"], meta["role"], meta["url"], meta["access"]) == (
        "described", "missing", "https://example.edu/exams", "sign-in")
    hit = refs("search", "sign-in", "--ref", ref, "--role", "missing")["results"][0]
    assert hit["locator"].startswith("missing-old-exams.md") and hit["url"] == "https://example.edu/exams"
    assert "missing-old-exams.md" in [f["file"] for f in refs("show", ref)["files"]]
    assert "cannot be used" in refs("write", ref, str(record), "--name", "context.md", "--title", "x",
                                    "--based-on", "description", ok=False)["error"]


def test_a_file_we_wrote_can_be_dropped_but_not_one_from_the_source(refs, course: Path, tmp_path: Path):
    ref = refs("add", str(course), "--kind", "course")["ref"]
    record = tmp_path / "gone.md"
    record.write_text("# Starter code\n\nA zip the tool could not read then.\n", encoding="utf-8")
    refs("write", ref, str(record), "--name", "missing-starter.md", "--title", "Missing: starter code",
         "--based-on", "description", "--role", "missing")
    dropped = refs("drop", ref, "missing-starter.md")
    assert dropped["dropped"] == "text/missing-starter.md"
    files = [f["file"] for f in refs("show", ref)["files"]]
    assert "missing-starter.md" not in files and "hw1.md" in files
    assert refs("search", "starter code", "--ref", ref, "--role", "missing")["results"] == []
    assert "made from the source" in refs("drop", ref, "hw1.md", ok=False)["error"]
    assert "not a text file" in refs("drop", ref, "nothing.md", ok=False)["error"]


def test_a_file_added_again_keeps_its_role(refs, course: Path):
    ref = refs("add", str(course), "--kind", "course")["ref"]
    refs("role", ref, "hw1.md", "--as", "assignment")
    refs("add", str(course / "hw1.md"), "--into", ref, "--replace")
    roles = {f["file"]: f.get("role") for f in refs("show", ref)["files"]}
    assert roles["hw1.md"] == "assignment"


def test_a_page_fixed_by_a_reader_is_labelled_and_kept_when_the_file_is_added_again(refs, tmp_path: Path):
    from test_refs import make_pdf

    pdf = tmp_path / "slides.pdf"
    pdf.write_bytes(make_pdf(["Keys identify rows", "user id name job 123 Jack TA", "Joins combine tables"]))
    ref = refs("add", str(pdf), "--kind", "course", "--title", "Slides")["ref"]
    table = tmp_path / "page2.md"
    table.write_text("| user_id | name | job |\n|---|---|---|\n| 123 | Jack | TA |\n", encoding="utf-8")
    fixed = refs("fix", ref, "slides.pdf.md", str(table), "--page", "2")
    assert fixed["transcribed_pages"] == "2" and fixed["content"] == "transcribed"

    hit = refs("search", "Jack", "--ref", ref)["results"][0]
    assert hit["locator"] == "slides.pdf.md › Page 2" and (hit["content"], hit["based_on"]) == ("transcribed", "viewing")
    assert refs("search", "Joins combine", "--ref", ref)["results"][0]["content"] == "extracted"

    # Added again, as when the converter improves: the fixed page stays as the reader wrote it.
    refs("add", str(pdf), "--into", ref, "--replace")
    text = (refs.path / ref / "text" / "slides.pdf.md").read_text(encoding="utf-8")
    assert "| 123 | Jack | TA |" in text and "user id name job" not in text and "Joins combine tables" in text
    # The header says which pages were transcribed, as ranges, and nothing the tool alone needs.
    meta, _ = frontmatter.split(text)
    assert meta["transcribed_pages"] == "2" and "corrected_pages" not in meta and "index" not in meta

    assert "has no page 9" in refs("fix", ref, "slides.pdf.md", str(table), "--page", "9", ok=False)["error"]
    heading = tmp_path / "bad.md"
    heading.write_text("## Page 2\n\nx\n", encoding="utf-8")
    assert "without its" in refs("fix", ref, "slides.pdf.md", str(heading), "--page", "2", ok=False)["error"]
