"""The form of a graded file's assessment: checked so it can be searched, only ever warned about."""

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.assessment import declared_kinds, problems
from course_copilot.cli import main

KINDS = ["quiz", "midterm", "final", "project"]
FILES = {"exam-1.md", "project.pdf.md"}


def found(text: str, kinds=KINDS) -> list[str]:
    return problems(yaml.safe_load(text), kinds, FILES)


@pytest.mark.parametrize("text", [
    """{kind: quiz, released: week 6 Mon, due: [{at: week 6 Sun 23:59}], graded: true, graded_on: completion,
        unlimited_attempts: true, submit: Coursera, points: 5}""",
    "{kind: midterm, retry_of: exam-1, score_cap: 92, attempts: 1, time_limit: '02:00:00', released: 2027-01-31}",
    "{kind: project, weight: 25, weight_of: project.pdf.md, due: [{part: plan, at: 2027-01-31 12:00}, {at: week 3}]}",
    "{kind: [midterm, final], weight: [{part: midterm, weight: 20}, {part: final, weight: 30}], released: session 2}",
    "{kind: quiz, weight: 3.75, released: [{part: a, at: week 4}], due: [{at: self-paced}]}",
    "{graded: false}",  # what is not graded need not say which graded work it is
    "{extra_credit: true, weight: 3}",  # on top of the grade, so of none of its kinds
    "{kind: quiz, late: two tokens}",  # a field of the course's own
    "{kind: quiz, points: , due: }",  # not filled in yet
])
def test_a_well_formed_assessment_has_no_problems(text: str):
    assert found(text) == []


@pytest.mark.parametrize("text, says", [
    ("due Friday", "assessment is a mapping"),
    ("{kind: quiz, wieght: 8}", "is it `weight`?"),
    ("{graded: true}", "kind is missing"),
    ("{kind: assignment quiz}", "kind 'assignment quiz' is not one"),
    ("{kind: quiz, released: banana}", "released 'banana'"),
    ("{kind: quiz, released: [{part: a}]}", "each entry of released"),
    ("{kind: quiz, due: week 6}", "due is a list"),
    ("{kind: quiz, due: [week 6]}", "each entry of due"),
    ("{kind: quiz, due: [{at: week 6 Sun 25:00}]}", "due 'week 6 Sun 25:00'"),
    ("{kind: quiz, due: [{at: '2027-02-31'}]}", "due '2027-02-31'"),
    ("{kind: quiz, weight: 8%}", "weight is a number"),
    ("{kind: quiz, weight: 10% for all 13 quizzes}", "weight is a number"),
    ("{kind: quiz, weight: 120}", "weight is a number"),
    ("{kind: quiz, graded: maybe}", "graded is true or false"),
    ("{kind: quiz, points: lots}", "points is a number"),
    ("{kind: quiz, points: true}", "points is a number"),
    ("{kind: quiz, attempts: unlimited}", "unlimited_attempts: true"),
    ("{kind: quiz, attempts: 2, unlimited_attempts: true}", "not both"),
    ("{kind: quiz, time_limit: 10:00:00}", "in quotes"),  # YAML reads it as a number
    ("{kind: quiz, score_cap: 92%}", "score_cap is a number"),
    ("{kind: quiz, submit: [Ed]}", "submit is a few words"),
    ("{kind: quiz, retry_of: exam-9}", "retry_of 'exam-9' is not a file"),
])
def test_each_mistake_is_said_once_with_how_to_write_it(text: str, says: str):
    [problem] = found(text)
    assert says in problem


def test_kinds_are_the_ones_the_course_declares():
    assert declared_kinds({"assessments": ["quiz", "final"], "grading": {"final": 60, "essay": 40}}) == [
        "quiz", "final", "essay"]
    assert declared_kinds({}) == [] and declared_kinds({"assessments": "quiz", "grading": 3}) == []
    assert found("{kind: anything}", kinds=[]) == [] and found("{graded: true}", kinds=[]) == []


def run(*args: str, stdin: str | None = None) -> dict:
    result = CliRunner().invoke(main, list(args), input=stdin)
    payload = json.loads(result.stdout)
    assert result.exit_code == 0 and payload["ok"], payload
    return payload


def test_a_course_is_warned_but_not_stopped(tmp_path: Path):
    course = tmp_path / "course"
    run("init", str(course), "--title", "Stats", "--no-git")
    manifest = course / "course.yaml"
    text = manifest.read_text(encoding="utf-8")
    assert "details: {}" in text
    manifest.write_text(text.replace("details: {}", "details: {assessments: [quiz]}"), encoding="utf-8", newline="\n")
    run("add", "assignment", "Quiz 1", "--unit", "Week 1", "--path", str(course))

    def give(assessment: dict) -> dict:
        outline = run("outline", "--path", str(course))["outline"]
        [item] = [item for unit in outline["units"] for item in unit["items"] if item["file"] == "quiz-1.md"]
        item["assessment"] = assessment
        return run("organize", "-", "--path", str(course), stdin=json.dumps(outline))

    old = {"kind": "quiz", "weight": "10% for all quizzes"}
    [warning] = give(old)["warnings"]
    assert warning.startswith("text/quiz-1.md: assessment: weight is a number")
    assert frontmatter.split((course / "text/quiz-1.md").read_text(encoding="utf-8"))[0]["assessment"] == old
    assert warning in run("validate", "--path", str(course))["warnings"]

    assert "warnings" not in give({"kind": "quiz", "due": [{"at": "week 1 Fri"}]})
    assert not [line for line in run("validate", "--path", str(course))["warnings"] if "assessment:" in line]


def test_a_library_is_warned_but_can_still_be_published(tmp_path: Path):
    source = tmp_path / "Intro Stats"
    source.mkdir()
    (source / "hw1.md").write_text("# HW1\n\nCount things.\n", encoding="utf-8")
    mine, checkout = str(tmp_path / "mine"), str(tmp_path / "team")
    run("refs", "new-library", checkout, "--title", "Team courses")
    run("refs", "--library", mine, "add", str(source), "--kind", "course")
    run("refs", "--library", mine, "meta", "intro-stats", "assessments=[homework]")
    outline = {"units": [{"title": "Unit 1", "items": [{"file": "hw1.md", "assessment": {"weight": "8%"}}]}]}
    given = run("refs", "--library", mine, "organize", "intro-stats", "-", stdin=json.dumps(outline))["warnings"]
    assert [line.split(": ")[2].split()[0] for line in given] == ["kind", "weight"]

    run("refs", "--library", mine, "share", "intro-stats", "--path", checkout)
    checked = run("refs", "check", "--path", checkout)
    assert checked["problems"] == [] and len(checked["warnings"]) == 2
    assert checked["warnings"][0]["ref"] == "intro-stats" and checked["warnings"][0]["file"].endswith("hw1.md")
