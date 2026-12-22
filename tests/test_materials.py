"""The instructor's own files: used where they are, and the index of them kept up to date."""

import json
import shutil
from datetime import date
from pathlib import Path

import pytest
import yaml
from test_cli import (append, built, contents, course, error, ok, old_course, plan_file, problems, read,  # noqa: F401 (fixtures)
                      run, set_meta)
from test_convert import make_pdf


def listed(root: Path) -> dict:
    found = ok("materials", "list", "--path", root)
    return {key: value for key, value in found.items() if value and key != "ok"}


def told(root: Path) -> str:
    _, payload = run("hook", "session-start", stdin=json.dumps({"cwd": str(root)}))
    return payload["hookSpecificOutput"]["additionalContext"]


def page(path: Path, title: str, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"<html><body><h1>{title}</h1><p>{text}</p></body></html>", encoding="utf-8")


def follow(root: Path, *folders: str) -> None:
    """List folders in course.yaml, as is agreed with the user."""
    path = root / "course.yaml"
    path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text(encoding="utf-8")), "materials": list(folders)}),
                    encoding="utf-8")


@pytest.fixture
def followed(built: Path, old_course: Path, monkeypatch) -> Path:
    """A course made inside the folder of an existing one, from the files there. Its own folder is returned."""
    shutil.copytree(old_course / "Week 1", built.parent / "Week 1")
    monkeypatch.chdir(built.parent)
    follow(built, "Week 1")
    ok("adopt", "Week 1", "--type", "lesson")
    return built


def test_material_is_used_where_it_is(followed: Path):
    home = followed.parent
    assert sorted(path.name for path in home.iterdir()) == [".claude", "AGENTS.md", "Week 1", "course-copilot"]
    assert sorted(path.name for path in (home / "Week 1").iterdir()) == [
        "Lecture 01 - Sampling.pptx", "data.csv", "hw1.pdf", "lab1.docx", "notes.html"]
    assert not (followed / "sources").exists() and not (followed / "media/week-1").exists()  # no second copy
    assert read(followed / "text/hw1.md")[0]["original"] == "../../Week 1/hw1.pdf"
    assert listed(followed) == {}
    said = told(home)
    assert "The course itself is the user's files" in said and "read only what they say" in said and "AGENTS.md" in said and "for details" not in said
    # --move cleans up what came from elsewhere, never this.
    page(home / "Week 1/extra.html", "Extra", "More.")
    result = ok("adopt", "Week 1/extra.html", "--type", "lesson", "--move")
    assert (home / "Week 1/extra.html").is_file() and "except" in result["originals"]
    assert "whole folder" in error("adopt", home, "--type", "lesson")


def test_only_the_folders_agreed_on_are_looked_through(followed: Path):
    home = followed.parent
    page(home / "Student work" / "grades.html", "Grades", "Private.")
    page(home / "Week 2" / "extra.html", "Extra", "More.")
    (home / "Week 1" / "~$lab1.docx").write_bytes(b"lock")
    (home / "Week 1" / ".DS_Store").write_bytes(b"x")
    assert listed(followed) == {}
    follow(followed, "Week 1", "Week 2")
    assert listed(followed)["new"] == ["Week 2/extra.html"]
    follow(followed, ".")
    assert listed(followed)["new"] == ["Student work/grades.html", "Week 2/extra.html"]  # and nothing of the course's own
    ok("materials", "done", "Student work", "Week 2/extra.html")
    assert listed(followed) == {}

    follow(followed)
    assert "No folders are listed" in told(home)
    follow(followed, "../elsewhere")
    assert "must be a path from the folder" in problems(followed)[0]


def test_markdown_is_followed_too(built: Path, monkeypatch):
    monkeypatch.chdir(built.parent)
    note = built.parent / "My notes" / "bias.md"
    note.parent.mkdir(parents=True)
    note.write_text("---\nlevel: easy\n---\n# Bias\n\nOne. See [data](data.csv).\n", encoding="utf-8")
    (note.parent / "data.csv").write_text("x\n", encoding="utf-8")
    ok("adopt", "My notes", "--type", "lesson")
    note.write_text("---\nlevel: hard\n---\n# Bias\n\nTwo. See [data](data.csv).\n", encoding="utf-8")
    [change] = listed(built)["changed"]
    assert change == {"material": "My notes/bias.md", "text": "text/bias.md", "text_edited": False}
    ok("materials", "refresh", "bias")
    meta, body, _ = read(built / "text/bias.md")
    assert meta["level"] == "hard" and meta["original"] == "../../My notes/bias.md"
    assert "Two. See [data](<../../My notes/data.csv>)." in body


def test_the_index_follows_a_changed_file_and_keeps_the_notes(followed: Path):
    text, notes = followed / "text/reading-notes.md", followed.parent / "Week 1/notes.html"
    set_meta(text, objectives=["read critically"])
    assert listed(followed) == {}  # notes about a file are no change to it
    page(notes, "Reading notes", "Read chapter 3.")
    assert listed(followed)["changed"] == [{"material": "Week 1/notes.html", "text": "text/reading-notes.md", "text_edited": False}]
    assert "up to date with them: Week 1/notes.html" in told(followed)  # opening a session was enough
    meta, body, _ = read(text)
    assert "chapter 3" in body and meta["objectives"] == ["read critically"] and listed(followed) == {}
    assert "up to date with them" not in told(followed)

    page(notes, "Reading notes", "Read chapter 4.")
    assert ok("materials", "refresh")["refreshed"] == ["Week 1/notes.html"]
    # A file that cannot be read leaves the text of it as it was, and says so.
    lab = followed.parent / "Week 1/lab1.docx"
    before = (followed / "text/lab-1-drawing-samples.md").read_text(encoding="utf-8")
    lab.write_bytes(b"not a document")
    assert "could not be read" in told(followed) and "Week 1/lab1.docx" in told(followed)
    assert (followed / "text/lab-1-drawing-samples.md").read_text(encoding="utf-8") == before


def test_the_index_follows_what_a_turn_changed(followed: Path, monkeypatch, tmp_path_factory):
    import os
    import time

    base = str(tmp_path_factory.mktemp("sessions"))
    monkeypatch.setattr("tempfile.gettempdir", lambda: base)
    event = json.dumps({"cwd": str(followed.parent), "session_id": "s"})
    run("hook", "stop", stdin=event)
    notes = followed.parent / "Week 1/notes.html"
    page(notes, "Reading notes", "Read chapter 7.")
    os.utime(notes, (time.time() + 5, time.time() + 5))
    result, _ = run("hook", "stop", stdin=event)
    assert result.exit_code == 0 and "chapter 7" in (followed / "text/reading-notes.md").read_text(encoding="utf-8")


def test_a_title_the_course_gave_stays_until_the_file_has_another(followed: Path):
    text, notes = followed / "text/reading-notes.md", followed.parent / "Week 1/notes.html"
    text.write_text(text.read_text(encoding="utf-8").replace("# Reading notes", "# Week 1 reading"), encoding="utf-8")
    page(notes, "Reading notes", "Read chapter 3.")
    ok("materials", "refresh")
    assert read(text)[2] == "Week 1 reading" and "chapter 3" in read(text)[1]
    page(notes, "Reading guide", "Read chapter 3.")
    ok("materials", "refresh")
    assert read(text)[2] == "Reading guide" and "[Reading guide](text/reading-notes.md)" in contents(followed)


def test_edited_text_is_never_replaced_unasked(followed: Path):
    text, notes = followed / "text/reading-notes.md", followed.parent / "Week 1/notes.html"
    append(text, "\nAdded by hand.\n")
    event = {"cwd": str(followed.parent), "tool_name": "Edit", "tool_input": {"file_path": str(text)}}
    _, payload = run("hook", "post-edit", stdin=json.dumps(event))
    assert "Put this change in that file instead" in payload["hookSpecificOutput"]["additionalContext"]
    page(notes, "Reading notes", "Read chapter 3.")
    assert ok("materials", "refresh")["left"] == ["Week 1/notes.html"] and "was left" in told(followed)
    assert "was edited" in error("materials", "refresh", "reading-notes") and "Added by hand" in read(text)[1]
    ok("materials", "done", "Week 1/notes.html")  # keep the text as it is
    assert listed(followed) == {} and "Added by hand" in read(text)[1]
    ok("materials", "refresh", "reading-notes", "--replace-edits")
    assert "Added by hand" not in read(text)[1] and "chapter 3" in read(text)[1]


def test_a_new_file_becomes_the_entry_planned_for_it(followed: Path):
    home = followed.parent
    ok("add", "lesson", "Lab 2", "--unit", "Week 1", "--path", followed)
    set_meta(followed / "text/lab-2.md", objectives=["draw a sample"])
    page(home / "Week 1/lab-2.html", "Lab 2: Bias", "Find the bias.")
    assert listed(followed)["new"] == ["Week 1/lab-2.html"]
    result = ok("adopt", "Week 1/lab-2.html", "--for", "lab-2")
    meta, body, title = read(followed / "text/lab-2.md")
    assert result["id"] == "lab-2" and title == "Lab 2" and "Find the bias." in body
    assert meta["objectives"] == ["draw a sample"] and meta["original"] == "../../Week 1/lab-2.html"
    assert contents(followed).count("lab-2.md") == 1 and listed(followed) == {}
    assert "already stands for" in error("adopt", "Week 1/notes.html", "--for", "lab-2")
    assert "already in the index" in error("adopt", "Week 1/lab-2.html", "--for", "syllabus")
    page(home / "Week 1/syllabus.html", "Syllabus", "New.")
    assert "--replace-edits" in error("adopt", "Week 1/syllabus.html", "--for", "syllabus")
    assert "--type" in error("adopt", "Week 1/lab-2.html")


def test_a_changed_picture_is_replaced(followed: Path):
    import io

    from PIL import Image
    from pptx import Presentation
    from pptx.util import Inches

    [old] = (followed / "media/lecture-01-sampling").iterdir()
    before = old.read_bytes()
    picture = io.BytesIO()
    Image.effect_noise((200, 200), 90).save(picture, "PNG")  # large enough to be shown as a figure
    picture.seek(0)
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Why we sample"
    slide.shapes.add_picture(picture, Inches(1), Inches(1))
    deck.save(followed.parent / "Week 1/Lecture 01 - Sampling.pptx")
    ok("materials", "refresh")
    [new] = (followed / "media/lecture-01-sampling").iterdir()
    assert new.read_bytes() != before
    assert [w for w in ok("validate")["warnings"] if "does not exist" in w] == []


def test_new_moved_and_deleted_files(followed: Path):
    home = followed.parent
    follow(followed, "Week 1", "Week 2")
    page(home / "Week 2" / "extra.html", "Extra", "More.")
    (home / "Unit one").mkdir()  # not a folder the course follows: what was moved there is found all the same
    shutil.move(home / "Week 1" / "hw1.pdf", home / "Unit one" / "homework.pdf")
    (home / "Unit one" / "private.pdf").write_bytes(make_pdf(["Not for the course."]))
    (home / "Week 1" / "lab1.docx").unlink()
    found = listed(followed)
    assert found["new"] == ["Week 2/extra.html"]
    assert found["moved"] == [{"from": "Week 1/hw1.pdf", "material": "Unit one/homework.pdf", "text": "text/hw1.md"}]
    assert found["missing"] == [{"material": "Week 1/lab1.docx", "text": "text/lab-1-drawing-samples.md"}]
    said = told(followed)
    assert "not in the index: Week 2/extra.html" in said and "moved, and the index follows" in said and "Gone, though" in said

    ok("materials", "done", "--all")  # everything but the missing one, which has to be named
    assert list(listed(followed)) == ["missing"]
    assert read(followed / "text/hw1.md")[0]["original"] == "../../Unit one/homework.pdf"
    assert ok("materials", "done", "Week 1/lab1.docx")["no_original_now"] == ["text/lab-1-drawing-samples.md"]
    assert "original" not in read(followed / "text/lab-1-drawing-samples.md")[0] and listed(followed) == {}

    # A renamed folder is a move of everything in it, noted by naming the folder.
    (home / "Week 1").rename(home / "Sampling")
    assert len(listed(followed)["moved"]) == 3 and "new" not in listed(followed)
    ok("materials", "done", "Sampling")
    assert listed(followed) == {} and "no material" in error("materials", "done", "nope.pdf")


def test_a_copy_of_the_course_without_the_files_beside_it_works(followed: Path, tmp_path_factory):
    # Under another name, and under the same one in a folder of other things.
    for name in ("databases", "course-copilot"):
        copy = tmp_path_factory.mktemp("elsewhere") / name
        (copy.parent / "other.html").write_text("mine", encoding="utf-8")
        shutil.copytree(followed, copy)
        assert ok("validate", "--path", copy)["errors"] == []
        assert len(listed(copy)["not_here"]) == 4 and "missing" not in listed(copy)
        said = told(copy)
        assert "4 text file(s) are not here" in said and "Gone" not in said
        # Work done in the copy leaves the record as good as it was for whoever has the files.
        before = json.loads((copy / ".imported.json").read_text(encoding="utf-8"))
        page(copy.parent / "Guest.html", "Guest", "Hello.")
        ok("adopt", copy.parent / "Guest.html", "--type", "lesson", "--path", copy)
        after = json.loads((copy / ".imported.json").read_text(encoding="utf-8"))
        assert before["texts"].items() <= after["texts"].items() and before["kept"] == after["kept"]


def test_online_material_has_a_file_saying_where_it_is(built: Path, tmp_path: Path, monkeypatch):
    monkeypatch.chdir(built.parent)
    url = "https://docs.example.com/d/xyz"
    result = ok("adopt", "-", "--type", "lesson", "--origin", url, stdin="# Survey design\n\nAsk.\n")
    assert result["online"] == ["sources/online/survey-design.link.md"]
    link = built / result["online"][0]
    meta, body, title = read(link)
    assert meta == {"url": url, "read": date.today()} and title == "Survey design"
    assert "[Survey design](../../text/survey-design.md)" in body
    assert listed(built)["online"] == [{"material": "course-copilot/sources/online/survey-design.link.md", "url": url,
                                        "text": "text/survey-design.md", "last_read": date.today().isoformat()}]
    assert "for details" not in told(built)

    # It is the user's to rename and file where they like: the URL is what ties it to the text.
    (built.parent / "Week 3").mkdir()
    follow(built, "Week 3")
    link = link.rename(built.parent / "Week 3/Survey slides.link.md")
    link.write_text(link.read_text(encoding="utf-8").replace(date.today().isoformat(), "2025-01-01"), encoding="utf-8")
    assert listed(built)["online"][0]["last_read"] == "2025-01-01"
    ok("materials", "done", "Week 3")
    assert listed(built)["online"][0]["last_read"] == date.today().isoformat()
    assert "says where online material is" in error("materials", "refresh", "Week 3/Survey slides.link.md")
    assert "says where online material is" in error("adopt", link, "--type", "lesson")

    # A stub is a link not read yet; a link the user adds is new until something is made from it.
    plan = plan_file(tmp_path, "units:\n  - title: W\n    items:\n      - {type: lesson, title: Midterm, "
                               "url: 'https://lms.example.edu/7', pending: an export}\n")
    [stub] = ok("add", "--from", plan)["online"]
    assert "read" not in read(built / stub)[0]
    (built.parent / "Week 3/mine.link.md").write_text("---\nurl: https://example.org/a\n---\n# A\n", encoding="utf-8")
    assert listed(built)["new"] == ["Week 3/mine.link.md"]


def test_files_of_the_same_name_from_elsewhere_do_not_collide(built: Path, tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("downloads")
    for week, text in (("a", "One."), ("b", "Two.")):
        (tmp_path / week).mkdir()
        (tmp_path / week / "notes.pdf").write_bytes(make_pdf([text]))
    ok("adopt", tmp_path / "a/notes.pdf", tmp_path / "b/notes.pdf", "--type", "lesson", "--path", built)
    originals = sorted(path.name for path in (built / "sources").glob("*.pdf"))
    assert originals == ["notes 2.pdf", "notes.pdf"] and listed(built) == {}


def test_pictures_of_a_pdf_with_spaces_in_its_name_are_linked(built: Path, tmp_path: Path):
    from PIL import Image

    Image.effect_noise((300, 300), 90).convert("RGB").save(tmp_path / "Week 1 figures.pdf")
    [item] = ok("adopt", tmp_path / "Week 1 figures.pdf", "--type", "lesson", "--path", built)["adopted"]
    [picture] = item["pictures"]
    assert f"../{picture}" in (built / item["path"]).read_text(encoding="utf-8")
    assert [w for w in ok("validate", "--path", built)["warnings"] if "link to" in w] == []


def test_a_large_file_git_left_as_a_pointer_is_not_a_change(followed: Path):
    import hashlib

    pdf = followed.parent / "Week 1/hw1.pdf"
    data = pdf.read_bytes()
    pdf.write_text("version https://git-lfs.github.com/spec/v1\n"
                   f"oid sha256:{hashlib.sha256(data).hexdigest()}\nsize {len(data)}\n", encoding="utf-8", newline="\n")
    assert listed(followed) == {}


def test_a_broken_record_is_explained_and_does_not_stop_a_session(followed: Path):
    (followed / ".imported.json").write_text("<<<<<<< HEAD\n", encoding="utf-8")
    assert "cannot be read" in error("materials", "list") and "cannot be read" in told(followed)
    (followed / ".imported.json").unlink()
    ok("materials", "done", "--all")
    assert listed(followed) == {}


def test_a_word_files_title_is_its_title_and_its_sections_are_kept(built: Path, monkeypatch):
    from docx import Document

    monkeypatch.chdir(built.parent)

    def write(step: str) -> None:
        word = Document()
        word.add_heading("Lab 1: Your first tables", 0)  # Word's Title style
        for section, text in (("What you will do", "Design two tables."), ("Steps", step)):
            word.add_heading(section, 1)
            word.add_paragraph(text)
        word.save("Lab 1.docx")

    write("Pick a key.")
    [item] = ok("adopt", "Lab 1.docx", "--type", "lesson")["adopted"]
    text = built / item["path"]
    assert item["id"] == "lab-1-your-first-tables"
    assert text.read_text(encoding="utf-8").count("Your first tables") == 1
    assert "# Lab 1: Your first tables\n\n## What you will do\n\nDesign two tables.\n\n## Steps" in read(text)[1]
    # Retitled in the course, it still follows the file.
    text.write_text(text.read_text(encoding="utf-8").replace("# Lab 1: Your first tables", "# Tables lab"), encoding="utf-8")
    write("Pick two keys.")
    assert ok("materials", "refresh")["refreshed"] == ["Lab 1.docx"]
    assert read(text)[2] == "Tables lab" and "Pick two keys." in read(text)[1] and "## What you will do" in read(text)[1]


def test_a_given_title_does_not_replace_a_section(built: Path, monkeypatch):
    from docx import Document

    monkeypatch.chdir(built.parent)
    word = Document()
    for section in ("What you will do", "Steps"):
        word.add_heading(section, 1)
        word.add_paragraph("Text.")
    word.save("Lab 2.docx")
    ok("add", "lesson", "Lab 2: Keys", "--unit", "Basics", "--path", built)
    ok("adopt", "Lab 2.docx", "--for", "lab-2-keys")
    assert read(built / "text/lab-2-keys.md")[1].strip().startswith("# Lab 2: Keys\n\n# What you will do")


def test_links_follow_a_renamed_folder(followed: Path):
    home, text = followed.parent, followed / "text/reading-notes.md"
    (home / "Week 1/notes.html").write_text(
        '<html><body><h1>Reading notes</h1><p>Do <a href="hw1.pdf#page=2">the homework</a>.</p></body></html>', encoding="utf-8")
    append(followed / "text/intro.md", "\nSee [the PDF](<../../Week 1/hw1.pdf#page=1>) and [data](<../../Week 1/data.csv>).\n")
    set_meta(followed / "text/intro.md", attachments=["../../Week 1/data.csv"])
    ok("materials", "refresh")
    (home / "Week 1").rename(home / "Sampling week")
    ok("materials", "refresh")
    assert read(followed / "text/intro.md")[0]["attachments"] == ["../../Sampling week/data.csv"] and listed(followed) == {}
    assert "[the PDF](<../../Sampling week/hw1.pdf#page=1>)" in (followed / "text/intro.md").read_text(encoding="utf-8")
    assert [w for w in ok("validate")["warnings"] if "does not exist" in w] == []
    page(home / "Sampling week/notes.html", "Reading notes", "Read chapter 8.")  # and that was not taken for an edit
    assert ok("materials", "refresh")["refreshed"] == ["Sampling week/notes.html"] and "chapter 8" in read(text)[1]
