"""Shared libraries: published by one checkout, read-only everywhere else, searched with the own library."""

import json
import os
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main


def run(*args: str, ok: bool = True) -> dict:
    result = CliRunner().invoke(main, list(args))
    payload = json.loads(result.stdout)
    assert payload["ok"] is ok, payload
    assert result.exit_code == (0 if ok else 1)
    return payload


@pytest.fixture
def mine(tmp_path: Path):
    """The CLI on one person's own library."""
    library = tmp_path / "mine"

    def refs(*args: str, ok: bool = True) -> dict:
        return run("refs", "--library", str(library), *args, ok=ok)

    refs.path = library
    return refs


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path / "Intro Stats"
    folder.mkdir()
    (folder / "sampling.md").write_text(
        "# Sampling\n\n## Sampling bias\n\nA biased sample misrepresents the population.\n", encoding="utf-8")
    return folder


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A fresh checkout of the shared library's repo, made a shared library."""
    folder = tmp_path / "course-refs"
    made = run("refs", "new-library", str(folder), "--title", "Team reference courses")
    assert made["library"] == "course-refs"
    return folder


def test_new_library_makes_a_plugin_with_a_homepage(checkout: Path):
    assert (checkout / "library.yaml").is_file()
    manifest = json.loads((checkout / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "course-refs" and manifest["version"] == "0.1.0"
    assert "Team reference courses" in (checkout / "index.md").read_text(encoding="utf-8")
    assert run("refs", "check", "--path", str(checkout))["references"] == 0
    run("refs", "new-library", str(checkout), "--title", "Again", ok=False)


def test_share_copies_a_reference_and_checks_it(mine, source: Path, checkout: Path):
    mine("add", str(source), "--kind", "course")
    shared = run("refs", "--library", str(mine.path), "share", "intro-stats", "--path", str(checkout))
    assert shared["replaced"] is False and shared["version"] == "0.1.1" and "problems" not in shared
    assert (checkout / "courses" / "intro-stats" / "text" / "sampling.md").is_file()
    assert not list(checkout.rglob("refs.db*"))
    home = (checkout / "index.md").read_text(encoding="utf-8")
    assert "## Courses" in home and "(courses/intro-stats/index.md)" in home


    shared = run("refs", "--library", str(mine.path), "share", "intro-stats", "--path", str(checkout))
    assert shared["replaced"] is True
    assert run("refs", "check", "--path", str(checkout / "courses" / "intro-stats"))["sections"] >= 1


def test_check_allows_a_plugin_to_carry_kits_too(checkout: Path):
    (checkout / "kits" / "uni").mkdir(parents=True)
    (checkout / "kits" / "uni" / "kit.yaml").write_text("title: University\n", encoding="utf-8")
    assert run("refs", "check", "--path", str(checkout))["problems"] == []


def test_a_misnamed_reference_folder_is_reported_not_skipped(mine, source: Path):
    mine("add", str(source), "--kind", "course")
    (mine.path / "intro-stats").rename(mine.path / "Intro Stats")
    failed = mine("reindex", ok=False)["failed"]
    assert failed[0]["ref"] == "Intro Stats" and "rename the folder" in failed[0]["reason"]
    assert mine("list")["not_indexed"][0]["ref"] == "Intro Stats"


def test_check_finds_what_is_wrong_and_fixes_the_homepage(mine, source: Path, checkout: Path):
    mine("add", str(source), "--kind", "course")
    run("refs", "--library", str(mine.path), "share", "intro-stats", "--path", str(checkout))
    index = checkout / "courses" / "intro-stats" / "context.md"
    meta, body = frontmatter.split(index.read_text(encoding="utf-8"))
    meta["title"] = "Renamed"
    index.write_text(frontmatter.join(meta, body), encoding="utf-8")
    (checkout / "stray").mkdir()

    found = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    problems = " ".join(problem["problem"] for problem in found)
    assert "not a reference" in problems and "out of date" in problems

    fixed = run("refs", "check", "--fix", "--path", str(checkout), ok=False)
    assert fixed["fixed"] == ["index.md"]
    assert "Renamed" in (checkout / "index.md").read_text(encoding="utf-8")
    assert all("out of date" not in problem["problem"] for problem in fixed["problems"])


@pytest.fixture
def team(mine, source: Path, checkout: Path, tmp_path: Path, monkeypatch):
    """Someone else's machine with the shared library installed, holding one shared reference."""
    mine("add", str(source), "--kind", "course", "--author", "Dr. Example")
    run("refs", "--library", str(mine.path), "share", "intro-stats", "--path", str(checkout))
    monkeypatch.setenv("COURSE_SHARED_REFS", str(checkout))
    library = tmp_path / "theirs"

    def refs(*args: str, ok: bool = True) -> dict:
        return run("refs", "--library", str(library), *args, ok=ok)

    refs.path = library
    return refs


def test_shared_references_are_searched_with_your_own(team, checkout: Path, tmp_path: Path):
    other = tmp_path / "notes.md"
    other.write_text("# My notes\n\nA biased sample, in my words.\n", encoding="utf-8")
    team("add", str(other), "--kind", "other")

    listed = team("list")
    assert [entry["library"] for entry in listed["libraries"]] == ["own", "course-refs"]
    by_id = {entry["ref"]: entry for entry in listed["references"]}
    assert by_id["intro-stats"]["library"] == "course-refs" and by_id["intro-stats"]["author"] == "Dr. Example"
    assert by_id["my-notes"]["library"] == "own"

    hits = team("search", "biased sample")["results"]
    assert {hit["library"] for hit in hits} == {"own", "course-refs"}
    shared_hit = next(hit for hit in hits if hit["library"] == "course-refs")
    assert shared_hit["path"].startswith(str(checkout.resolve()))
    assert team("get", shared_hit["section"])["library"] == "course-refs"


def test_shared_references_cannot_be_changed_in_place(team, tmp_path: Path):
    notes = tmp_path / "n.md"
    notes.write_text("# Notes\n\nMore.\n", encoding="utf-8")
    for args in (("notes", "intro-stats", str(notes), "--based-on", "notes"),
                 ("add", str(notes), "--into", "intro-stats"),
                 ("remove", "intro-stats"),
                 ("add", str(notes), "--kind", "other", "--id", "intro-stats", "--replace")):
        assert "course-refs" in team(*args, ok=False)["error"]


def test_a_copy_hides_the_shared_reference_until_removed(team, checkout: Path):
    copied = team("copy", "intro-stats")
    assert copied["copied_from"] == "course-refs"
    assert Path(copied["path"]).parent == team.path
    listed = {entry["ref"]: entry for entry in team("list")["references"]}
    assert listed["intro-stats"]["library"] == "own" and listed["intro-stats"]["hides"] == "course-refs"
    team("copy", "intro-stats", ok=False)

    removed = team("remove", "intro-stats")
    assert removed["now_from"] == "course-refs"
    assert team("show", "intro-stats")["library"] == "course-refs"
    assert (checkout / "courses" / "intro-stats" / "index.md").is_file()


def test_an_updated_shared_library_is_reindexed_without_asking(team, checkout: Path):
    assert team("search", "telescope")["results"] == []
    page = checkout / "courses" / "intro-stats" / "text" / "sampling.md"
    page.write_text(page.read_text(encoding="utf-8") + "\n## Telescope\n\nA telescope gathers light.\n",
                    encoding="utf-8")
    os.utime(page, ns=(page.stat().st_atime_ns, page.stat().st_mtime_ns + 10_000_000))
    assert team("search", "telescope")["results"][0]["library"] == "course-refs"


def test_shared_libraries_are_found_among_installed_plugins(team, checkout: Path, tmp_path: Path, monkeypatch):
    claude = tmp_path / "claude-config"
    (claude / "plugins").mkdir(parents=True)
    installed = {"version": 2, "plugins": {
        "course-refs@cazoodle": [{"scope": "user", "installPath": str(checkout), "version": "0.1.1"}],
        "something-else@market": [{"scope": "user", "installPath": str(tmp_path / "not-a-library")}],
    }}
    (claude / "plugins" / "installed_plugins.json").write_text(json.dumps(installed), encoding="utf-8")
    monkeypatch.delenv("COURSE_SHARED_REFS")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    assert [entry["library"] for entry in team("list")["libraries"]] == ["own", "course-refs"]

    # Without that file, or with nothing readable in it, there are simply no shared libraries.
    (claude / "plugins" / "installed_plugins.json").write_text("not json", encoding="utf-8")
    assert [entry["library"] for entry in team("list")["libraries"]] == ["own"]
    assert team("list")["references"] == []


def test_share_reports_a_broken_reference_as_json(mine, source: Path, checkout: Path):
    mine("add", str(source), "--kind", "course")
    (mine.path / "intro-stats" / "context.md").write_text("---\n: : not yaml\n---\n# x\n", encoding="utf-8")
    error = run("refs", "--library", str(mine.path), "share", "intro-stats", "--path", str(checkout), ok=False)["error"]
    assert "context.md" in error


def test_a_shared_library_files_each_reference_under_its_kind(mine, source: Path, checkout: Path, monkeypatch):
    mine("add", str(source), "--kind", "course")
    mine("link", "https://openlibrary.org/isbn/9780367279509", "--kind", "book", "--id", "lohr-sampling-3e",
         "--title", "Sampling: Design and Analysis")
    for ref in ("intro-stats", "lohr-sampling-3e"):
        run("refs", "--library", str(mine.path), "share", ref, "--path", str(checkout))
    assert (checkout / "courses" / "intro-stats" / "index.md").is_file()
    assert (checkout / "books" / "lohr-sampling-3e" / "index.md").is_file()
    assert not (checkout / "intro-stats").exists()
    home = (checkout / "index.md").read_text(encoding="utf-8")
    assert "(courses/intro-stats/index.md)" in home and "(books/lohr-sampling-3e/index.md)" in home
    assert run("refs", "check", "--path", str(checkout))["problems"] == []

    # Found where it is filed: someone reading the shared library searches and shows both.
    monkeypatch.setenv("COURSE_SHARED_REFS", str(checkout))
    reader = str(checkout.parent / "reader")
    hits = run("refs", "--library", reader, "search", "Sampling Design Analysis", "--kind", "book")["results"]
    assert [hit["ref"] for hit in hits][:1] == ["lohr-sampling-3e"] and hits[0]["library"] == "course-refs"
    shown = run("refs", "--library", reader, "show", "intro-stats")
    assert shown["path"] == str(checkout / "courses" / "intro-stats")


def test_check_reports_references_filed_in_the_wrong_place(mine, source: Path, checkout: Path):
    mine("add", str(source), "--kind", "course")
    run("refs", "--library", str(mine.path), "share", "intro-stats", "--path", str(checkout))
    (checkout / "courses" / "intro-stats").rename(checkout / "intro-stats")  # filed flat, as before kind folders
    (checkout / "books").mkdir()
    (checkout / "books" / "notes.txt").write_text("not a reference\n", encoding="utf-8")
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    assert any(p.get("ref") == "intro-stats" and "courses/intro-stats/" in p["problem"] for p in problems)
    assert any(p.get("path", "").endswith("notes.txt") and "not a reference" in p["problem"] for p in problems)

    # Sharing again files it where it belongs and drops the misplaced copy.
    run("refs", "--library", str(mine.path), "share", "intro-stats", "--path", str(checkout))
    assert (checkout / "courses" / "intro-stats").is_dir() and not (checkout / "intro-stats").exists()


def test_several_references_are_shared_with_one_check(mine, source: Path, checkout: Path):
    mine("add", str(source), "--kind", "course")
    mine("link", "https://openlibrary.org/isbn/9780367279509", "--kind", "book", "--id", "lohr-sampling-3e",
         "--title", "Sampling: Design and Analysis")
    shared = run("refs", "--library", str(mine.path), "share", "intro-stats", "lohr-sampling-3e", "--path", str(checkout))
    assert [entry["ref"] for entry in shared["shared"]] == ["intro-stats", "lohr-sampling-3e"]
    assert shared["version"] == "0.1.1"  # raised once
    assert (checkout / "books" / "lohr-sampling-3e" / "context.md").is_file()
    assert "no reference with id" in run("refs", "--library", str(mine.path), "share", "intro-stats", "nope",
                                         "--path", str(checkout), ok=False)["error"]


def _course_with_a_video(mine, source: Path) -> str:
    mine("add", str(source), "--kind", "course")
    return mine("link", "https://example.org/v1", "--kind", "video", "--title", "Lecture 1", "--id", "intro-stats-lec01",
                "--part-of", "intro-stats")["ref"]


def test_a_part_is_filed_inside_the_reference_it_is_part_of(mine, source: Path, checkout: Path, monkeypatch):
    video = _course_with_a_video(mine, source)
    shared = run("refs", "--library", str(mine.path), "share", video, "intro-stats", "--path", str(checkout))
    assert [entry["ref"] for entry in shared["shared"]] == ["intro-stats", video]  # the whole goes first
    nested = checkout / "courses" / "intro-stats" / "videos" / video
    assert (nested / "context.md").is_file() and not (checkout / "videos").exists()
    assert shared["shared"][1]["part_of"] == "intro-stats"
    assert f"(courses/intro-stats/videos/{video}/index.md)" in (checkout / "index.md").read_text(encoding="utf-8")
    assert run("refs", "check", "--path", str(checkout))["problems"] == []

    # Sharing the course again keeps its parts.
    (source / "more.md").write_text("# More\n\nAnother page.\n", encoding="utf-8")
    mine("add", str(source / "more.md"), "--into", "intro-stats")
    run("refs", "--library", str(mine.path), "share", "intro-stats", "--path", str(checkout))
    assert (nested / "context.md").is_file()
    assert not any(p.name.startswith(".sharing") for p in checkout.iterdir())
    assert run("refs", "check", "--path", str(checkout))["problems"] == []

    # A reader finds the part, and a copy of the course leaves its parts behind.
    monkeypatch.setenv("COURSE_SHARED_REFS", str(checkout))
    reader = str(checkout.parent / "reader")
    assert run("refs", "--library", reader, "show", video)["path"] == str(nested)
    assert run("refs", "--library", reader, "show", "intro-stats")["parts"] == [video]
    copied = Path(run("refs", "--library", reader, "copy", "intro-stats")["path"])
    assert (copied / "context.md").is_file() and not (copied / "videos").exists()


def test_check_reports_a_part_filed_apart_from_its_whole(mine, source: Path, checkout: Path):
    video = _course_with_a_video(mine, source)
    run("refs", "--library", str(mine.path), "share", video, "--path", str(checkout))
    assert (checkout / "videos" / video).is_dir()  # its course is not shared yet: filed at the top
    assert run("refs", "check", "--path", str(checkout))["problems"] == []

    # Sharing the course brings its parts with it: the video moves inside the course, so the course is whole.
    shared = run("refs", "--library", str(mine.path), "share", "intro-stats", "--path", str(checkout))
    assert {entry["ref"] for entry in shared["shared"]} == {"intro-stats", video}
    inside = checkout / "courses" / "intro-stats" / "videos" / video
    assert inside.is_dir() and not (checkout / "videos" / video).exists()

    # A part moved out of its course by hand is reported.
    shutil.move(str(inside), str(checkout / "videos" / video))
    shutil.rmtree(checkout / "courses" / "intro-stats" / "videos")
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    assert any(p.get("ref") == video and f"courses/intro-stats/videos/{video}/" in p["problem"] for p in problems)

    (checkout / "courses" / "intro-stats" / "videos").mkdir()
    (checkout / "courses" / "intro-stats" / "videos" / "notes.txt").write_text("stray\n", encoding="utf-8")
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    assert any(p.get("path", "").endswith("notes.txt") and "not a reference" in p["problem"] for p in problems)

    # Sharing it again files it inside its course.
    (checkout / "courses" / "intro-stats" / "videos" / "notes.txt").unlink()
    run("refs", "--library", str(mine.path), "share", video, "--path", str(checkout))
    assert (checkout / "courses" / "intro-stats" / "videos" / video).is_dir() and not (checkout / "videos" / video).exists()
    assert run("refs", "check", "--path", str(checkout))["problems"] == []


def test_each_course_holds_its_own_copy_of_a_paper(mine, tmp_path: Path, checkout: Path):
    # Two courses that use one paper each hold a copy, as a part of the course.
    notes = tmp_path / "notes.md"
    notes.write_text("## Summary\n\nStratified sampling, from its abstract.\n", encoding="utf-8")
    for code in ("a", "b"):
        folder = tmp_path / f"Stats {code.upper()}"
        folder.mkdir()
        (folder / "home.md").write_text(f"# Stats {code.upper()}\n\nThe paper: [Sampling](ref:sampling).\n",
                                        encoding="utf-8")
        mine("add", str(folder), "--kind", "course")
    first = mine("link", "https://doi.org/10.1000/Sampling.1", "--kind", "article", "--title", "Sampling",
                 "--meta", "doi=10.1000/Sampling.1", "--part-of", "stats-a", "--notes", str(notes),
                 "--based-on", "description")
    second = mine("link", "https://doi.org/10.1000/Sampling.1", "--kind", "article", "--title", "Sampling",
                  "--meta", "doi=10.1000/sampling.1", "--part-of", "stats-b", "--notes", str(notes),
                  "--based-on", "description")
    # The second copy is told apart by its course, and each knows of the other.
    assert first["ref"] == "sampling" and second["ref"] == "sampling-stats-b"
    listed = {ref["ref"]: ref for ref in mine("list")["references"]}
    assert listed["sampling"]["copies"] == ["sampling-stats-b"] and "copies" not in listed["stats-a"]

    # A search gives the work once, saying which other copies hold it.
    results = mine("search", "stratified")["results"]
    assert len(results) == 1 and results[0]["also_in"] == ["sampling-stats-b" if results[0]["ref"] == "sampling"
                                                          else "sampling"]

    # Sharing a course brings its copy; a course that links a work it does not hold is reported.
    run("refs", "--library", str(mine.path), "share", "stats-a", "--path", str(checkout))
    run("refs", "--library", str(mine.path), "share", "stats-b", "--path", str(checkout))
    assert (checkout / "courses" / "stats-a" / "articles" / "sampling" / "context.md").is_file()
    assert (checkout / "courses" / "stats-b" / "articles" / "sampling-stats-b" / "context.md").is_file()
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    borrowed = [p for p in problems if "a work this course does not hold" in p["problem"]]
    assert [p["ref"] for p in borrowed] == ["stats-b"] and "part of stats-a" in borrowed[0]["problem"]


def test_a_book_stands_by_itself_and_courses_share_it(mine, tmp_path: Path, checkout: Path, monkeypatch):
    notes = tmp_path / "notes.md"
    notes.write_text("## Summary\n\nStratified sampling, from its table of contents.\n", encoding="utf-8")
    for code in ("a", "b"):
        folder = tmp_path / f"Stats {code.upper()}"
        folder.mkdir()
        (folder / "home.md").write_text(f"# Stats {code.upper()}\n\nThe textbook: [Sampling](ref:sampling).\n",
                                        encoding="utf-8")
        mine("add", str(folder), "--kind", "course")
    book = ("link", "https://openlibrary.org/isbn/9780131873254", "--kind", "book", "--title", "Sampling",
            "--meta", "isbn=978-0-13-187325-4", "--notes", str(notes), "--based-on", "description")
    assert "stands by itself" in mine(*book, "--part-of", "stats-a", ok=False)["error"]
    assert mine(*book)["ref"] == "sampling"
    assert "part of none" in mine("meta", "sampling", "part_of=stats-a", ok=False)["error"]
    # The same book under another id, linked or with its text, is refused; putting this one again is not.
    again = ("--kind", "book", "--title", "Sampling, again", "--meta", "isbn=9780131873254")
    assert "already holds this book as 'sampling'" in mine("link", "https://x.org/s", *again, ok=False)["error"]
    assert "already holds this book as 'sampling'" in mine("add", str(notes), *again, ok=False)["error"]
    assert mine(*book, "--replace")["ref"] == "sampling"

    # A course brings the book it links, filed at the top; the next course links the same one.
    shared = run("refs", "--library", str(mine.path), "share", "stats-a", "--path", str(checkout))
    assert {entry["ref"] for entry in shared["shared"]} == {"stats-a", "sampling"}
    run("refs", "--library", str(mine.path), "share", "stats-b", "--path", str(checkout))
    top = checkout / "books" / "sampling"
    assert (top / "context.md").is_file() and not list((checkout / "courses").glob("*/books"))
    assert run("refs", "check", "--path", str(checkout))["problems"] == []

    # The library's own copy counts too.
    monkeypatch.setenv("COURSE_SHARED_REFS", str(checkout))
    reader = str(tmp_path / "reader")
    assert "already holds this book" in run("refs", "--library", reader, "link", "https://x.org/s", *again, ok=False)["error"]
    assert {ref["ref"] for ref in run("refs", "--library", reader, "list", "--uses", "sampling")["references"]} \
        == {"stats-a", "stats-b"}

    # A book put inside a course, or held twice, is reported.
    context = top / "context.md"
    context.write_text(context.read_text(encoding="utf-8").replace("kind: book\n", "kind: book\npart_of: stats-a\n"),
                       encoding="utf-8")
    shutil.copytree(top, checkout / "books" / "sampling-2")
    second = checkout / "books" / "sampling-2" / "context.md"
    second.write_text(second.read_text(encoding="utf-8").replace("id: sampling\n", "id: sampling-2\n"), encoding="utf-8")
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    assert any(p.get("ref") == "sampling" and "stands by itself" in p["problem"] for p in problems)
    assert any(p.get("ref") == "sampling-2" and "the same book as sampling" in p["problem"] for p in problems)


def test_a_copied_link_can_be_replaced_with_its_text(mine, tmp_path: Path, checkout: Path, monkeypatch):
    notes = tmp_path / "notes.md"
    notes.write_text("## Summary\n\nWhat it says.\n", encoding="utf-8")
    mine("link", "https://x.org/book", "--kind", "book", "--title", "Sampling", "--notes", str(notes),
         "--based-on", "description")
    run("refs", "--library", str(mine.path), "share", "sampling", "--path", str(checkout))
    monkeypatch.setenv("COURSE_SHARED_REFS", str(checkout))
    reader = ("refs", "--library", str(tmp_path / "reader"))
    text = tmp_path / "book.md"
    text.write_text("# Sampling\n\nThe whole text.\n", encoding="utf-8")
    add = ("add", str(text), "--kind", "book", "--id", "sampling", "--title", "Sampling", "--replace")
    assert "already a reference in the shared library" in run(*reader, *add, ok=False)["error"]
    run(*reader, "copy", "sampling")
    assert run(*reader, *add)["documents"] == 1
    shown = run(*reader, "show", "sampling")
    assert shown["library"] == "own" and not shown.get("link_only")
