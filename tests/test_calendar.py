"""A course's term calendar, text/calendar.md, laid out week by week by `course calendar`."""

import json
from pathlib import Path

import pytest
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

def run(*args: str, ok: bool = True) -> dict:
    result = CliRunner().invoke(main, list(args))
    payload = json.loads(result.stdout)
    assert payload["ok"] is ok, payload
    assert result.exit_code == (0 if ok else 1)
    return payload


@pytest.fixture
def course(tmp_path: Path) -> Path:
    folder = tmp_path / "stats"
    run("init", str(folder), "--title", "Intro Stats")
    folder = folder / "course-copilot"
    (folder / "text" / "calendar.md").write_text(CALENDAR, encoding="utf-8")
    return folder


def set_meets(course: Path, days: list[str]) -> None:
    path = course / "text" / "calendar.md"
    meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
    meta["meets"] = days
    path.write_text(frontmatter.join(meta, body), encoding="utf-8")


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


def test_a_course_without_a_calendar_is_told_how_to_write_one(tmp_path: Path):
    folder = tmp_path / "stats"
    run("init", str(folder), "--title", "Intro Stats")
    message = run("calendar", "--path", str(folder), ok=False)["error"]
    assert "text/calendar.md" in message and "`starts`" in message and "kit" not in message
