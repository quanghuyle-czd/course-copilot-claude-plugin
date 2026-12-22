"""What must never be lost or mixed up: the instructor's files, and the notes about them."""

import json
import multiprocessing
import os
from pathlib import Path

import pytest
from test_cli import append, error, ok, read, run, set_meta
from test_materials import follow, listed, told

from course_copilot import frontmatter, materials, textfile
from course_copilot.workspace import COURSE_DIR


def note(path: Path, title: str, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {title}\n\n{text}\n", encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    """An instructor's folder with a course, following all of it."""
    base = tmp_path / "sessions"
    base.mkdir()
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(base))
    folder = tmp_path / "Databases"
    folder.mkdir()
    monkeypatch.chdir(folder)
    ok("init", ".", "--title", "Databases")
    follow(folder / COURSE_DIR, ".")
    return folder


def text(home: Path, name: str) -> Path:
    return home / COURSE_DIR / "text" / f"{name}.md"


def labs(home: Path, *numbers: int) -> None:
    for number in numbers:
        note(home / f"Week 1/lab-{number}.md", f"Lab {number}", f"Body {number}.")
    ok("adopt", *[f"Week 1/lab-{number}.md" for number in numbers], "--type", "lab")
    for number in numbers:
        set_meta(text(home, f"lab-{number}"), objectives=[f"about {number}"])


def stop(home: Path) -> tuple[int, str]:
    result, _ = run("hook", "stop", stdin=json.dumps({"cwd": str(home), "session_id": "s"}))
    return result.exit_code, result.stderr


def start(home: Path) -> str:
    _, payload = run("hook", "session-start", stdin=json.dumps({"cwd": str(home), "session_id": "s"}))
    return payload["hookSpecificOutput"]["additionalContext"]


# ---- the instructor's files -----------------------------------------------------------------------------------


def test_convert_never_writes_over_a_file(home: Path, office):
    note(home / "a.md", "A", "a")
    note(home / "b.md", "B", "b")
    assert "already exists" in error("convert", "a.md", "--to", "b.md")
    (home / "deck.pptx").write_bytes(b"x")
    assert "already exists" in error("convert", "deck.pptx", "--pdf", "b.md")
    assert "b" in (home / "b.md").read_text(encoding="utf-8")


@pytest.mark.skipif(os.name == "nt", reason="making links needs rights on Windows")
def test_a_linked_folder_is_the_instructors_own(home: Path, tmp_path: Path):
    drive = tmp_path / "drive"
    note(drive / "deck.md", "Deck", "One.")
    (home / "Slides").symlink_to(drive)
    follow(home / COURSE_DIR, "Slides")
    ok("adopt", "Slides", "--type", "lecture", "--move")
    assert (drive / "deck.md").is_file() and not (home / COURSE_DIR / "sources").exists()
    assert read(text(home, "deck"))[0]["original"] == "../../Slides/deck.md" and listed(home) == {}
    append(drive / "deck.md", "\nTwo.\n")
    assert ok("materials", "refresh")["refreshed"] == ["Slides/deck.md"] and "Two." in read(text(home, "deck"))[1]


def test_markdown_from_elsewhere_is_copied(home: Path, tmp_path: Path):
    note(tmp_path / "old/idea.md", "Idea", "One.")
    ok("adopt", tmp_path / "old/idea.md", "--type", "lecture", "--move")
    assert not (tmp_path / "old/idea.md").exists()
    assert "One." in (home / COURSE_DIR / "sources/idea.md").read_text(encoding="utf-8")
    assert read(text(home, "idea"))[0]["original"] == "../sources/idea.md"


# ---- notes and edits ------------------------------------------------------------------------------------------


def test_tying_a_file_to_an_entry_keeps_what_was_written_there(home: Path):
    labs(home, 1)
    append(text(home, "lab-1"), "\nPRECIOUS\n")
    assert "--replace-edits" in error("adopt", "Week 1/lab-1.md", "--for", "lab-1")
    (home / "Week 1/lab-1.md").rename(home / "Week 1/lab one.md")
    append(home / "Week 1/lab one.md", "\nMore.\n")
    assert "--replace-edits" in error("adopt", "Week 1/lab one.md", "--for", "lab-1")
    assert "PRECIOUS" in read(text(home, "lab-1"))[1]
    ok("adopt", "Week 1/lab one.md", "--for", "lab-1", "--replace-edits")
    meta, body, _ = read(text(home, "lab-1"))
    assert "More." in body and "PRECIOUS" not in body and meta["objectives"] == ["about 1"] and listed(home) == {}

    ok("add", "lab", "Later", "--unit", "Week 1")
    set_meta(text(home, "later"), pending="the handout")
    append(text(home, "later"), "\nA draft.\n")
    note(home / "Week 1/later.md", "Later", "Handout.")
    assert "--replace-edits" in error("adopt", "Week 1/later.md", "--for", "later")
    assert "goes with --for" in error("adopt", "Week 1/later.md", "--type", "lab", "--replace-edits")


def test_a_file_renamed_and_changed_is_tied_to_its_entry(home: Path):
    labs(home, 1)
    (home / "Week 1/lab-1.md").rename(home / "Week 1/lab one.md")
    append(home / "Week 1/lab one.md", "\nMore.\n")
    assert "--for" in told(home)
    ok("adopt", "Week 1/lab one.md", "--for", "lab-1")  # nobody edited the text, so nothing is in the way
    assert "More." in read(text(home, "lab-1"))[1] and listed(home) == {}


def test_a_note_wins_over_what_the_file_says_until_the_file_says_something_new(home: Path):
    path = home / "lec.md"
    path.write_text("---\nduration: 50\nroom: A\nlevel: easy\n---\n# Lec\n\nOne.\n", encoding="utf-8")
    ok("adopt", "lec.md", "--type", "lecture")
    set_meta(text(home, "lec"), duration=75)
    path.write_text("---\nduration: 50\nroom: B\n---\n# Lec\n\nTwo.\n", encoding="utf-8")
    ok("materials", "refresh")
    meta, body, _ = read(text(home, "lec"))
    assert (meta["duration"], meta["room"]) == (75, "B") and "level" not in meta and "Two." in body
    path.write_text("---\nduration: 60\nroom: B\n---\n# Lec\n\nTwo.\n", encoding="utf-8")
    ok("materials", "refresh")
    assert read(text(home, "lec"))[0]["duration"] == 60


def test_comments_in_the_notes_stay(home: Path):
    labs(home, 1)
    path = text(home, "lab-1")
    whole = path.read_text(encoding="utf-8").replace("objectives:", "# ask Ana first\nobjectives:")
    path.write_text(whole, encoding="utf-8")
    append(home / "Week 1/lab-1.md", "\nMore.\n")
    ok("materials", "refresh")
    (home / "Week 1").rename(home / "Week one")
    ok("materials", "refresh")
    after = path.read_text(encoding="utf-8")
    assert "# ask Ana first" in after and "More." in after and "../../Week one/lab-1.md" in after


def test_updating_metadata_keeps_the_rest_of_it():
    before = "---\ntype: lab  # a comment\nlist:\n- a\n- b\ntext: |\n  one\n  two\nold: 1\n---\n\nBody\n"
    meta, body = frontmatter.split(before)
    del meta["old"]
    after = frontmatter.update(before, {**meta, "list": ["c"], "new": None}, body)
    assert after == "---\ntype: lab  # a comment\nlist:\n- c\ntext: |\n  one\n  two\nnew:\n---\n\nBody\n"
    assert frontmatter.split(frontmatter.update('---\n{"a": 1}\n---\nB\n', {"a": 2}, "B"))[0] == {"a": 2}


def test_an_index_stopped_half_way_is_no_edit(home: Path):
    labs(home, 1)
    record = (home / COURSE_DIR / ".imported.json").read_bytes()
    append(home / "Week 1/lab-1.md", "\nMore.\n")
    ok("materials", "refresh")
    (home / COURSE_DIR / ".imported.json").write_bytes(record)  # the text was written, and its note was not
    assert ok("materials", "refresh")["refreshed"] == ["Week 1/lab-1.md"] and listed(home) == {}


# ---- which file is which --------------------------------------------------------------------------------------


def test_renumbered_files_keep_their_own_notes(home: Path):
    labs(home, 1, 2)
    (home / "Week 1/lab-2.md").rename(home / "Week 1/lab-3.md")
    (home / "Week 1/lab-1.md").rename(home / "Week 1/lab-2.md")
    append(text(home, "lab-1"), "")
    ok("materials", "refresh")
    for number, now in ((1, 2), (2, 3)):
        meta, body, _ = read(text(home, f"lab-{number}"))
        assert meta["original"] == f"../../Week 1/lab-{now}.md" and meta["objectives"] == [f"about {number}"]
        assert f"Body {number}." in body
    assert listed(home) == {}


def test_two_files_that_swap_names(home: Path):
    labs(home, 1, 2)
    one, two, spare = (home / f"Week 1/{name}.md" for name in ("lab-1", "lab-2", "spare"))
    one.rename(spare), two.rename(one), spare.rename(two)
    ok("materials", "refresh")
    assert read(text(home, "lab-1"))[0]["original"] == "../../Week 1/lab-2.md" and "Body 1." in read(text(home, "lab-1"))[1]
    assert read(text(home, "lab-2"))[0]["original"] == "../../Week 1/lab-1.md" and listed(home) == {}


def test_a_file_that_takes_a_deleted_ones_name(home: Path):
    labs(home, 1, 2)
    (home / "Week 1/lab-1.md").replace(home / "Week 1/lab-2.md")
    ok("materials", "refresh")
    assert "Body 2." in read(text(home, "lab-2"))[1]  # not the other lab's text under these notes
    append(home / "Week 1/lab-2.md", "\nMore.\n")
    ok("materials", "refresh")
    assert "More." in read(text(home, "lab-1"))[1] and "Body 2." in read(text(home, "lab-2"))[1]
    assert listed(home) == {"missing": [{"material": "Week 1/lab-2.md", "text": "text/lab-2.md"}]}
    assert "not there any more" in error("materials", "refresh", "lab-2")
    ok("materials", "done", "Week 1/lab-2.md")
    assert listed(home) == {} and "original" not in read(text(home, "lab-2"))[0]
    assert read(text(home, "lab-1"))[0]["original"] == "../../Week 1/lab-2.md"


def test_a_lab_started_as_a_copy_of_another(home: Path):
    labs(home, 1, 2)
    one, two = home / "Week 1/lab-1.md", home / "Week 1/lab-2.md"
    two.write_bytes(one.read_bytes())
    append(one, "\nChanged.\n")
    ok("materials", "refresh")
    assert "Changed." in read(text(home, "lab-1"))[1] and "Body 1." in read(text(home, "lab-2"))[1]
    assert read(text(home, "lab-2"))[0]["original"] == "../../Week 1/lab-2.md" and listed(home) == {}


def test_identical_files_move_with_their_own_folders(home: Path):
    for week in (1, 2):
        note(home / f"Week {week}/reflection.md", "Reflection", "Same.")
        note(home / f"Week {week}/other.md", f"Other {week}", f"Body {week}.")
        ok("adopt", f"Week {week}", "--type", "lab")
    before = {path.name: read(path)[0]["original"] for path in text(home, "x").parent.glob("*.md") if "original" in read(path)[0]}
    (home / "Week 1").rename(home / "Unit B")  # so that their order alone would mislead
    (home / "Week 2").rename(home / "Unit A")
    ok("materials", "refresh")
    for name, original in before.items():
        assert read(text(home, name[:-3]))[0]["original"] == original.replace("Week 1", "Unit B").replace("Week 2", "Unit A")
    assert listed(home) == {}


def test_a_backup_copy_is_not_taken_for_the_file(home: Path):
    follow(home / COURSE_DIR, "Week 1")
    labs(home, 1)
    (home / "Archive").mkdir()
    (home / "Archive/lab-1.md").write_bytes((home / "Week 1/lab-1.md").read_bytes())
    (home / "Week 1/lab-1.md").rename(home / "Week 1/lab one.md")
    append(home / "Week 1/lab one.md", "\nNew.\n")
    ok("materials", "refresh")
    assert listed(home) == {"new": ["Week 1/lab one.md"], "missing": [
        {"material": "Week 1/lab-1.md", "text": "text/lab-1.md", "copy": "Archive/lab-1.md"}]}


def test_other_spellings_of_a_name_are_the_same_file(home: Path):
    note(home / "Week 1/Lab.md", "Lab", "x")
    if not (home / "week 1/LAB.md").exists():
        pytest.skip("names differ by case here")
    ok("adopt", "week 1/LAB.md", "--type", "lab")
    assert read(text(home, "lab"))[0]["original"] == "../../Week 1/Lab.md"
    (home / "Week 1/Lab.md").rename(home / "Week 1/lab.md")
    ok("materials", "refresh")
    assert read(text(home, "lab"))[0]["original"] == "../../Week 1/lab.md"
    follow(home / COURSE_DIR, "week 1")
    assert listed(home) == {}


def test_a_file_in_the_index_is_not_adopted_twice(home: Path):
    labs(home, 1)
    assert "already in the index, as text/lab-1.md" in error("adopt", "Week 1/lab-1.md", "--type", "lab")
    note(home / "Week 1/lab-2.md", "Lab 2", "x")
    result = ok("adopt", "Week 1", "--type", "lab")
    assert [entry["id"] for entry in result["adopted"]] == ["lab-2"]
    assert result["already_indexed"] == [{"material": "Week 1/lab-1.md", "text": "text/lab-1.md"}]


# ---- hooks ----------------------------------------------------------------------------------------------------


def _open(folder: str) -> None:
    run("hook", "session-start", stdin=json.dumps({"cwd": folder, "session_id": str(os.getpid())}))


@pytest.mark.skipif(os.name == "nt", reason="uses fork, to share this test's temporary folder")
def test_sessions_opened_together_do_not_confuse_the_index(home: Path):
    labs(home, *range(1, 13))
    fork = multiprocessing.get_context("fork")
    for turn in range(2):
        for path in (home / "Week 1").iterdir():
            append(path, f"\nTurn {turn}.\n")
        sessions = [fork.Process(target=_open, args=(str(home),)) for _ in range(3)]
        for session in sessions:
            session.start()
        for session in sessions:
            session.join()
        assert listed(home) == {}
    assert not list((home / COURSE_DIR).glob(".imported.json.*"))


def test_one_broken_file_does_not_stop_a_session(home: Path):
    labs(home, 1)
    text(home, "zz").write_text("---\nobjectives: [unclosed\n---\n# Z\n", encoding="utf-8")
    (home / COURSE_DIR / "context.md").write_text("---\na: [b\n---\n", encoding="utf-8")
    (home / "Week 1/lab-1.md").rename(home / "Week 1/lab.md")
    said = start(home)
    assert "index follows them: text/lab-1.md" in said and "context.md cannot be read" in said
    append(home / "Week 1/lab.md", "\nMore.\n")
    assert "up to date with them: Week 1/lab.md" in start(home)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file permissions that apply")
def test_what_cannot_be_opened_or_checked_is_said(home: Path):
    labs(home, 1, 2)
    append(home / "Week 1/lab-1.md", "\nMore.\n")
    (home / "Week 1/lab-1.md").chmod(0)
    assert "could not be opened" in start(home)
    (home / "Week 1/lab-1.md").chmod(0o600)
    (home / "Week 1").chmod(0)
    try:
        said = start(home)
        assert "could not be opened" in said and "Gone" not in said
    finally:
        (home / "Week 1").chmod(0o700)
    (home / COURSE_DIR / ".imported.json").unlink()
    assert "Nothing was noted" in start(home)


def test_the_end_of_a_turn_sees_moves_and_older_versions(home: Path):
    labs(home, 1)
    start(home)
    lab = home / "Week 1/lab-1.md"
    note(home / "old.md", "Lab 1", "An older one.")
    os.utime(home / "old.md", (1_000_000_000, 1_000_000_000))
    (home / "old.md").replace(lab)
    assert stop(home) == (0, "") and "An older one." in read(text(home, "lab-1"))[1]
    lab.rename(home / "Week 1/lab.md")
    assert stop(home) == (0, "") and read(text(home, "lab-1"))[0]["original"] == "../../Week 1/lab.md"


def test_the_end_of_a_turn_says_once_what_it_left(home: Path):
    labs(home, 1, 2)
    append(text(home, "lab-1"), "\nBy hand.\n")
    start(home)
    append(home / "Week 1/lab-1.md", "\nMore.\n")
    code, said = stop(home)
    assert code == 2 and "Week 1/lab-1.md" in said and "Ask the user which to keep" in said
    assert stop(home) == (0, "")
    append(home / "Week 1/lab-2.md", "\nMore.\n")
    assert stop(home) == (0, "") and "More." in read(text(home, "lab-2"))[1]


def test_only_files_that_could_be_a_moved_one_are_read(home: Path, monkeypatch):
    labs(home, 1)
    (home / "recording.mp4").write_bytes(b"0" * 5000)
    note(home / "fresh.md", "Fresh", "x")
    looked: list[str] = []
    real = materials.fingerprint
    monkeypatch.setattr(materials, "fingerprint", lambda path: looked.append(path.name) or real(path))
    assert listed(home) == {"new": ["fresh.md", "recording.mp4"]} and looked == ["lab-1.md"]
    looked.clear()
    monkeypatch.setattr(materials, "_is_away", lambda path: True)  # in the cloud only: opening it would download it
    assert "changed" not in listed(home) and looked == []


# ---- text from other systems ----------------------------------------------------------------------------------


def test_text_saved_by_windows_programs(home: Path):
    (home / "bom.md").write_bytes(b"\xef\xbb\xbf---\nlevel: easy\n---\n# Bom\r\n\r\nx\r\n")
    (home / "old.txt").write_bytes("Café “quoted”".encode("cp1252"))
    ok("adopt", "bom.md", "old.txt", "--type", "lecture")
    assert read(text(home, "bom"))[0]["level"] == "easy" and "Café “quoted”" in read(text(home, "old"))[1]
    assert textfile.decode("naïve café – \xff".encode()[:-2] + b"\xff") == "naïve café – \ufffd"
    assert textfile.decode("né".encode("utf-16")) == "né"
