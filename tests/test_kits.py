"""Kits: laid over a preset by `course init`, tracked for changes, saved from a course, and term calendars."""

import json
import os
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main

CALENDAR = """---
title: Fall 2026
type: calendar
term: 2026-fall
starts: 2026-08-24
ends: 2026-12-11
no_classes:
  - {date: 2026-09-07, name: Labor Day}
  - {from: 2026-11-25, to: 2026-11-27, name: Thanksgiving break}
finals: {from: 2026-12-07, to: 2026-12-11}
---

# Fall 2026

The university's dates for the fall term.
"""

POLICY = """---
type: document
---

# Academic integrity in {{course_title}}

Work you hand in must be your own.
"""


def run(*args: str, ok: bool = True) -> dict:
    result = CliRunner().invoke(main, list(args))
    payload = json.loads(result.stdout)
    assert payload["ok"] is ok, payload
    assert result.exit_code == (0 if ok else 1)
    return payload


def make_kit(kits_dir: Path, name: str, files: dict[str, str], terms: dict[str, str] = (), title: str = "A kit") -> Path:
    folder = kits_dir / name
    (folder / "files").mkdir(parents=True)
    (folder / "kit.yaml").write_text(yaml.safe_dump({"title": title, "description": "For tests."}), encoding="utf-8")
    for rel, text in files.items():
        (folder / "files" / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / "files" / rel).write_text(text, encoding="utf-8")
    for term, text in dict(terms).items():
        (folder / "calendars").mkdir(exist_ok=True)
        (folder / "calendars" / f"{term}.md").write_text(text, encoding="utf-8")
    return folder


@pytest.fixture
def own_kits() -> Path:
    return Path(os.environ["COURSE_KITS_DIR"])


@pytest.fixture
def uni(own_kits: Path) -> Path:
    """An institution's kit: a policy every course must carry, and a term calendar."""
    return make_kit(own_kits, "uni", {"text/policies/integrity.md": POLICY}, {"2026-fall": CALENDAR}, "University")


@pytest.fixture
def course(tmp_path: Path, uni: Path) -> Path:
    folder = tmp_path / "stats"
    made = run("init", str(folder), "--title", "Intro Stats", "--kit", "uni", "--term", "2026-fall", "--no-git")
    assert made["kits"] == ["uni"] and made["calendar"] == "text/calendar.md"
    assert "meets" in made["calendar_next_step"]
    return folder


def set_meets(course: Path, days: list[str]) -> None:
    path = course / "text" / "calendar.md"
    meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
    meta["meets"] = days
    path.write_text(frontmatter.join(meta, body), encoding="utf-8")


def test_init_lays_a_kit_over_the_preset(course: Path):
    policy = (course / "text" / "policies" / "integrity.md").read_text(encoding="utf-8")
    assert "# Academic integrity in Intro Stats" in policy
    assert (course / "text" / "syllabus.md").is_file()  # from the preset
    lock = yaml.safe_load((course / "kits.lock").read_text(encoding="utf-8"))
    assert set(lock["kits"]["uni"]) == {"text/policies/integrity.md", "text/calendar.md"}
    assert lock["kits"]["uni"]["text/calendar.md"]["from"] == "calendars/2026-fall.md"
    # The term's calendar is one of the course's text files, typed `calendar`.
    meta, _ = frontmatter.split((course / "text" / "calendar.md").read_text(encoding="utf-8"))
    assert (meta["type"], meta["term"]) == ("calendar", "2026-fall") and "status" not in meta
    report = run("validate", "--path", str(course))
    assert (report["errors"], report["warnings"]) == ([], [])
    # The preset's and the kit's documents are the course-wide unit the outline starts with.
    [course_wide] = run("outline", "--path", str(course))["outline"]["units"]
    assert course_wide["title"] == "Course-wide"
    assert sorted(item["file"] for item in course_wide["items"]) == [
        "calendar.md", "policies/integrity.md", "schedule.md", "syllabus.md"]
    home = (course / "index.md").read_text(encoding="utf-8")
    assert "- [Academic integrity in Intro Stats](text/policies/integrity.md)" in home
    assert "- [Fall 2026](text/calendar.md)" in home


def test_later_kits_win_and_a_kit_can_bring_its_own_format(tmp_path: Path, own_kits: Path, uni: Path):
    fmt = (Path(__file__).parents[1] / "src/course_copilot/templates/presets/workshop/course.yaml").read_text(
        encoding="utf-8")
    make_kit(own_kits, "dept", {"course.yaml": fmt,
                                "style.md": "---\ntype: style\n---\n\n# Style\n\n## Kinds of file\n\n### Session\n\n- **Hook**\n",
                                "text/policies/integrity.md": POLICY.replace("own.", "own, as the department says.")})
    folder = tmp_path / "c"
    run("init", str(folder), "--title", "Ws", "--kit", "uni", "--kit", "dept", "--no-git")
    assert set(yaml.safe_load((folder / "course.yaml").read_text(encoding="utf-8"))["types"]) == {"session", "exercise"}
    assert "department says" in (folder / "text" / "policies" / "integrity.md").read_text(encoding="utf-8")
    lock = yaml.safe_load((folder / "kits.lock").read_text(encoding="utf-8"))
    assert "text/policies/integrity.md" in lock["kits"]["dept"] and "uni" not in lock["kits"]
    assert run("validate", "--path", str(folder))["errors"] == []


def test_init_refuses_unknown_kits_and_terms_before_writing(tmp_path: Path, uni: Path):
    assert "no kit named 'nope'" in run("init", str(tmp_path / "a"), "--title", "A", "--kit", "nope", ok=False)["error"]
    assert not (tmp_path / "a").exists()
    assert "needs --kit" in run("init", str(tmp_path / "b"), "--title", "B", "--term", "2026-fall", ok=False)["error"]
    assert "2027-spring" in run("init", str(tmp_path / "c"), "--title", "C", "--kit", "uni", "--term", "2027-spring",
                                "--no-git", ok=False)["error"]
    assert not (tmp_path / "c").exists()  # nothing half-made to stop a second try


def test_calendar_lists_meetings_week_by_week(course: Path):
    assert "meets" in run("calendar", "--path", str(course))["note"]
    set_meets(course, ["Monday", "wed"])
    cal = run("calendar", "--path", str(course))
    weeks = cal["weeks"]
    assert weeks[0] == {"week": 1, "from": "2026-08-24", "to": "2026-08-30",
                        "meetings": ["2026-08-24", "2026-08-26"], "no_classes": []}
    assert weeks[2]["meetings"] == ["2026-09-09"]
    assert weeks[2]["no_classes"] == [{"date": "2026-09-07", "name": "Labor Day", "would_meet": True}]
    thanksgiving = weeks[13]
    assert thanksgiving["meetings"] == ["2026-11-23"]
    assert [day["date"] for day in thanksgiving["no_classes"]] == ["2026-11-25", "2026-11-26", "2026-11-27"]
    assert weeks[-1]["finals"] is True and weeks[-1]["meetings"] == []
    assert cal["meetings"] == sum(len(week["meetings"]) for week in weeks) == 28


def test_a_broken_calendar_is_a_validation_error(course: Path):
    path = course / "text" / "calendar.md"
    path.write_text(path.read_text(encoding="utf-8").replace("ends: 2026-12-11", "ends: 12/11/2026"), encoding="utf-8")
    errors = run("validate", "--path", str(course), ok=False)["errors"]
    assert any("calendar.md" in error and "YYYY-MM-DD" in error for error in errors)
    assert "YYYY-MM-DD" in run("calendar", "--path", str(course), ok=False)["error"]


def test_status_tells_edits_from_kit_changes_and_update_takes_the_safe_ones(course: Path, uni: Path):
    assert run("kit", "status", "--path", str(course))["counts"] == {"current": 2}

    policy = uni / "files" / "text" / "policies" / "integrity.md"
    policy.write_text(POLICY + "\nAlso: cite your sources.\n", encoding="utf-8")
    set_meets(course, ["mon"])  # the course's own edit to its calendar
    states = {item["file"]: item["state"] for item in run("kit", "status", "--path", str(course))["files"]}
    assert states == {"text/policies/integrity.md": "kit_changed", "text/calendar.md": "edited"}

    updated = run("kit", "update", "--path", str(course))
    assert updated["updated"] == ["text/policies/integrity.md"] and "to_merge" not in updated
    assert "cite your sources" in (course / "text" / "policies" / "integrity.md").read_text(encoding="utf-8")
    assert "meets" in (course / "text" / "calendar.md").read_text(encoding="utf-8")  # the edit is kept

    calendar = uni / "calendars" / "2026-fall.md"
    calendar.write_text(CALENDAR.replace("Labor Day", "Labour Day"), encoding="utf-8")
    merge = run("kit", "update", "--path", str(course))["to_merge"]
    assert merge[0]["file"] == "text/calendar.md" and merge[0]["kit_file"] == str(calendar.resolve())


def test_an_unedited_calendar_takes_the_kits_new_dates_and_stays_a_text_file(course: Path, uni: Path):
    calendar = uni / "calendars" / "2026-fall.md"
    calendar.write_text(CALENDAR.replace("Labor Day", "Labour Day"), encoding="utf-8")
    states = {item["file"]: item["state"] for item in run("kit", "status", "--path", str(course))["files"]}
    assert states["text/calendar.md"] == "kit_changed"
    assert run("kit", "update", "--path", str(course))["updated"] == ["text/calendar.md"]
    meta, _ = frontmatter.split((course / "text" / "calendar.md").read_text(encoding="utf-8"))
    assert meta["type"] == "calendar" and "status" not in meta
    assert meta["no_classes"][0]["name"] == "Labour Day"
    assert run("kit", "status", "--path", str(course))["counts"] == {"current": 2}
    assert run("validate", "--path", str(course))["errors"] == []


def test_moving_to_another_term_keeps_meeting_days_and_edits(course: Path, uni: Path):
    set_meets(course, ["tue", "thu"])
    policy = course / "text" / "policies" / "integrity.md"
    policy.write_text(policy.read_text(encoding="utf-8") + "\nOur own addition.\n", encoding="utf-8")
    (uni / "calendars" / "2027-spring.md").write_text(
        CALENDAR.replace("2026-fall", "2027-spring").replace("Fall 2026", "Spring 2027")
        .replace("2026-08-24", "2027-01-11").replace("2026-12-11", "2027-05-07"), encoding="utf-8")

    moved = run("kit", "apply", "uni", "--term", "2027-spring", "--path", str(course))
    assert moved["written"] == ["text/calendar.md"] and moved["kept"] == ["text/policies/integrity.md"]
    assert "next_step" not in moved
    meta, _ = frontmatter.split((course / "text" / "calendar.md").read_text(encoding="utf-8"))
    assert meta["term"] == "2027-spring" and meta["meets"] == ["tue", "thu"]
    assert "Our own addition." in policy.read_text(encoding="utf-8")
    assert run("calendar", "--path", str(course))["starts"] == "2027-01-11"
    states = {item["file"]: item["state"] for item in run("kit", "status", "--path", str(course))["files"]}
    assert states["text/calendar.md"] == "edited"  # the carried-over meeting days are the course's own


def test_apply_to_an_existing_course_keeps_its_own_files(tmp_path: Path, own_kits: Path, uni: Path):
    folder = tmp_path / "old"
    run("init", str(folder), "--title", "Old", "--no-git")
    (folder / "text" / "policies").mkdir()
    (folder / "text" / "policies" / "integrity.md").write_text("---\ntype: document\nstatus: draft\n---\n\n# Ours\n",
                                                                encoding="utf-8")
    applied = run("kit", "apply", "uni", "--term", "2026-fall", "--path", str(folder))
    assert applied["kept"] == ["text/policies/integrity.md"] and applied["written"] == ["text/calendar.md"]
    # What the kit brought is placed with the course-wide documents; the course's own file was not the kit's to place.
    assert applied["placed"] == ["calendar.md"]
    assert "Ours" in (folder / "text" / "policies" / "integrity.md").read_text(encoding="utf-8")
    run("kit", "apply", "uni", "--replace", "--path", str(folder))
    assert "Academic integrity" in (folder / "text" / "policies" / "integrity.md").read_text(encoding="utf-8")
    items = run("outline", "--path", str(folder))["outline"]["units"][0]["items"]
    assert [item["file"] for item in items] == ["schedule.md", "syllabus.md", "calendar.md", "policies/integrity.md"]
    assert run("validate", "--path", str(folder))["errors"] == []


def test_save_a_course_as_a_kit_and_start_another_from_it(course: Path, tmp_path: Path, own_kits: Path):
    set_meets(course, ["tue", "thu"])
    policy = course / "text" / "policies" / "integrity.md"
    policy.write_text(policy.read_text(encoding="utf-8") + "\nIntro Stats students may work in pairs.\n",
                      encoding="utf-8")
    (course / "text" / "credits.md").write_text("---\ntype: credits\nstatus: planned\n---\n\n# Credits\n",
                                                encoding="utf-8")
    run("add", "lecture", "Why we sample", "--unit", "Week 1", "--path", str(course))
    saved = run("kit", "save", "my-format", "--title", "My format", "--path", str(course))
    assert saved["terms"] == ["2026-fall"]
    # The format, the style and the course-wide documents; never content, credits or the course's own calendar.
    assert sorted(saved["files"]) == ["AGENTS.md", "course.yaml", "style.md", "text/policies/integrity.md",
                                      "text/schedule.md", "text/syllabus.md"]
    kit = own_kits / "my-format"
    assert "title: {{course_title_yaml}}" in (kit / "files" / "course.yaml").read_text(encoding="utf-8")
    saved_policy = (kit / "files" / "text" / "policies" / "integrity.md").read_text(encoding="utf-8")
    assert "# Academic integrity in {{course_title}}" in saved_policy
    assert "Intro Stats students may work in pairs." in saved_policy  # prose is never rewritten
    assert saved["title_left_in"] == ["text/policies/integrity.md"]
    meta, _ = frontmatter.split((kit / "calendars" / "2026-fall.md").read_text(encoding="utf-8"))
    assert "meets" not in meta and meta["term"] == "2026-fall"

    run("kit", "save", "my-format", "--title", "Again", "--path", str(course), ok=False)
    other = tmp_path / "other"
    run("init", str(other), "--title", "Probability", "--kit", "my-format", "--term", "2026-fall", "--no-git")
    assert "Probability" in (other / "text" / "policies" / "integrity.md").read_text(encoding="utf-8")
    assert yaml.safe_load((other / "course.yaml").read_text(encoding="utf-8"))["title"] == "Probability"


def test_save_to_a_checkout_makes_a_plugin(course: Path, tmp_path: Path):
    checkout = tmp_path / "team-kits"
    saved = run("kit", "save", "stats-dept", "--title", "Stats department", "--include", "text/policies",
                "--to", str(checkout), "--path", str(course))
    assert saved["files"] == ["text/policies/integrity.md"]
    assert json.loads((checkout / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["name"] == "team-kits"
    assert (checkout / "kits" / "stats-dept" / "kit.yaml").is_file()


def test_kits_from_plugins_are_found_and_own_kits_hide_them(tmp_path: Path, own_kits: Path, monkeypatch):
    plugin = tmp_path / "plugin"
    make_kit(plugin / "kits", "uni", {"text/a.md": "---\ntype: document\nstatus: planned\n---\n\n# A\n"}, title="Published")
    monkeypatch.setenv("COURSE_SHARED_KITS", str(plugin / "kits"))
    listed = run("kit", "list")
    assert [(kit["kit"], kit["writable"]) for kit in listed["kits"]] == [("uni", False)]

    make_kit(own_kits, "uni", {}, title="Mine")
    listed = run("kit", "list")
    assert [(kit["kit"], kit["title"]) for kit in listed["kits"]] == [("uni", "Mine")]
    assert listed["hidden"][0]["kit"] == "uni"

    claude = tmp_path / "claude"
    (claude / "plugins").mkdir(parents=True)
    installed = {"plugins": {"kits@team": [{"installPath": str(plugin)}]}}
    (claude / "plugins" / "installed_plugins.json").write_text(json.dumps(installed), encoding="utf-8")
    monkeypatch.delenv("COURSE_SHARED_KITS")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    assert run("kit", "show", "uni")["title"] == "Mine"
    assert listed["hidden"][0]["hides"] == str((plugin / "kits" / "uni").resolve())


def test_kit_text_is_written_with_unix_line_endings(tmp_path: Path, own_kits: Path):
    folder = make_kit(own_kits, "windows", {})
    (folder / "files" / "text").mkdir()
    (folder / "files" / "text" / "rules.md").write_bytes(b"---\r\ntype: document\r\nstatus: planned\r\n---\r\n\r\n# Rules\r\n")
    run("init", str(tmp_path / "c"), "--title", "C", "--kit", "windows", "--no-git")
    assert b"\r" not in (tmp_path / "c" / "text" / "rules.md").read_bytes()
    assert run("kit", "status", "--path", str(tmp_path / "c"))["counts"] == {"current": 1}
    assert run("validate", "--path", str(tmp_path / "c"))["errors"] == []


def test_a_kit_that_breaks_course_yaml_is_a_json_error(tmp_path: Path, own_kits: Path, course: Path):
    make_kit(own_kits, "broken", {"course.yaml": "title: {{course_title_yaml}}\ntypo_key: 1\ntypes: {lecture: {}}\n"})
    error = run("init", str(tmp_path / "b"), "--title", "B", "--kit", "broken", "--no-git", ok=False)["error"]
    assert "course.yaml is not valid" in error and "course.yaml" in error.split("(")[1]
    assert "course.yaml is not valid" in run("kit", "apply", "broken", "--replace", "--path", str(course),
                                             ok=False)["error"]


def test_renaming_a_course_does_not_look_like_a_kit_change(course: Path, own_kits: Path):
    manifest = course / "course.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace('"Intro Stats"', '"Statistics I"'),
                        encoding="utf-8")
    make_kit(own_kits, "extra", {"text/extra.md": "---\ntype: document\nstatus: planned\n---\n\n# {{course_title}} extra\n"})
    run("kit", "apply", "extra", "--path", str(course))
    states = {item["file"]: item["state"] for item in run("kit", "status", "--path", str(course))["files"]}
    assert states == {"text/policies/integrity.md": "current", "text/calendar.md": "current",
                      "text/extra.md": "current"}
    assert "- [Statistics I extra](text/extra.md)" in (course / "index.md").read_text(encoding="utf-8")


def test_plugins_installed_for_another_project_are_left_out(tmp_path: Path, monkeypatch):
    plugin = tmp_path / "plugin"
    make_kit(plugin / "kits", "theirs", {})
    claude = tmp_path / "claude"
    (claude / "plugins").mkdir(parents=True)

    def install(project: Path) -> list[str]:
        installed = {"plugins": {"kits@team": [{"scope": "project", "projectPath": str(project),
                                                "installPath": str(plugin)}]}}
        (claude / "plugins" / "installed_plugins.json").write_text(json.dumps(installed), encoding="utf-8")
        return [kit["kit"] for kit in run("kit", "list")["kits"]]

    monkeypatch.delenv("COURSE_SHARED_KITS")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    assert install(tmp_path / "another-project") == []
    assert install(Path.cwd()) == ["theirs"]
