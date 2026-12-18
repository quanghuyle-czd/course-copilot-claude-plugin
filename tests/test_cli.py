import json
import os
import shutil
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main
from course_copilot.markdown import first_h1
from course_copilot.scaffold import presets


def run(*args, stdin: str | None = None):
    result = CliRunner().invoke(main, [str(arg) for arg in args], input=stdin)
    return result, (json.loads(result.stdout) if result.stdout.strip() else None)


def ok(*args, stdin: str | None = None) -> dict:
    result, payload = run(*args, stdin=stdin)
    assert result.exit_code == 0 and payload["ok"] is True, result.output
    return payload


def error(*args, stdin: str | None = None) -> str:
    result, payload = run(*args, stdin=stdin)
    assert result.exit_code == 1 and payload["ok"] is False, result.output
    return payload["error"]


def problems(course: Path) -> list[str]:
    """Validation errors for a course that is expected to have some."""
    result, payload = run("validate", "--path", course)
    assert result.exit_code == 1 and payload["ok"] is False, payload
    return payload["errors"]


def gaps(course: Path, *, about: str = "") -> list[str]:
    """Validation warnings for a course that still passes, optionally only those mentioning `about`."""
    return [warning for warning in ok("validate", "--path", course)["warnings"] if about in warning]


def other_gaps(course: Path) -> list[str]:
    """Validation warnings other than blank required fields, which material brought in often has."""
    return [warning for warning in gaps(course) if "is required for type" not in warning]


def read(path: Path) -> tuple[dict, str, str | None]:
    """A markdown file's metadata, body and title (its first heading)."""
    meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
    return meta, body, first_h1(body)


def set_meta(path: Path, **changes) -> None:
    meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
    meta.update(changes)
    path.write_text(frontmatter.join(meta, body), encoding="utf-8")


def append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def contents(course: Path) -> str:
    """The outline as index.md shows it: everything from "## Contents" on."""
    home = (course / "index.md").read_text(encoding="utf-8")
    return home[home.index("## Contents"):]


HINT = "<!-- The course overview: who it is for, what they will be able to do, and how it runs. -->"


def write_overview(course: Path, text: str) -> None:
    """Put hand-written text in the homepage's overview, where people write it."""
    home = course / "index.md"
    home.write_text(home.read_text(encoding="utf-8").replace(HINT, text), encoding="utf-8")


def plan_file(folder: Path, text: str) -> Path:
    path = folder / "plan.yaml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def course(tmp_path: Path) -> Path:
    """A fresh self-paced course: content types lesson and quiz, and its syllabus in the Course-wide unit."""
    ok("init", tmp_path, "--title", 'Stats: an "intro"', "--preset", "self-paced")
    return tmp_path


@pytest.fixture
def built(course: Path) -> Path:
    """The course with a unit holding two lessons."""
    ok("add", "lesson", "Intro", "--unit", "Basics", "--path", course)
    ok("add", "lesson", "Next steps", "--unit", "Basics", "--path", course)
    return course


INTRO = "text/intro.md"
NEXT = "text/next-steps.md"
SYLLABUS = "text/syllabus.md"


# ---- init -------------------------------------------------------------------------


def test_init_writes_a_valid_course_with_a_homepage(course: Path):
    for rel in ("course.yaml", "AGENTS.md", ".gitignore", ".claude/settings.json", "index.md", "context.md", "style.md",
                SYLLABUS):
        assert (course / rel).is_file(), rel
    # What each kind of file holds is in the conventions; a course lists in style.md only the kinds it builds its own way.
    assert not (course / "templates").exists()
    assert "## Kinds of file" in (course / "style.md").read_text(encoding="utf-8")
    for folder in ("text", "raw", "media"):
        assert (course / folder).is_dir(), folder
    assert not (course / "admin").exists() and not (course / "content").exists()
    assert (course / "AGENTS.md").read_text(encoding="utf-8").startswith('# Stats: an "intro"')
    # context.md and style.md have the sections of a course's profile and teaching style in the reference library.
    context = (course / "context.md").read_text(encoding="utf-8")
    assert '# Context: Stats: an "intro"' in context and "## At a glance" in context and "## Works used" in context
    style = (course / "style.md").read_text(encoding="utf-8")
    assert '# Style: Stats: an "intro"' in style and "## Recurring devices" in style and "## Voice" in style
    # Course-wide documents are text files like any other, of the built-in type `document`.
    meta, _, title = read(course / SYLLABUS)
    assert meta == {"type": "document"} and title == 'Stats: an "intro": syllabus'
    manifest = yaml.safe_load((course / "course.yaml").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 2 and manifest["details"] == {} and "levels" not in manifest

    home = (course / "index.md").read_text(encoding="utf-8")
    assert frontmatter.split(home)[0] == {"type": "course", "title": 'Stats: an "intro"'}
    assert HINT in home
    assert contents(course) == '## Contents\n\n### Course-wide\n\n- [Stats: an "intro": syllabus](text/syllabus.md)\n'

    payload = ok("validate", "--path", course)
    assert (payload["errors"], payload["warnings"], payload["items"]) == ([], [], 1)


def test_init_puts_the_course_under_git_unless_it_already_is_or_is_told_not_to(tmp_path: Path):
    assert "initialised" in ok("init", tmp_path / "a", "--title", "A")["git"]
    assert (tmp_path / "a" / ".git").is_dir()
    assert "already inside" in ok("init", tmp_path / "a" / "nested", "--title", "B")["git"]
    assert not (tmp_path / "a" / "nested" / ".git").exists()
    assert "git" not in ok("init", tmp_path / "c", "--title", "C", "--no-git")
    assert not (tmp_path / "c" / ".git").exists()


@pytest.mark.skipif(os.name == "nt", reason="the shell wrapper is for macOS, Linux and Git Bash")
def test_the_wrapper_explains_a_missing_uv(tmp_path: Path):
    import subprocess

    wrapper = Path(__file__).parent.parent / "bin" / "course"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    if shutil.which("uv", path=env["PATH"]):
        pytest.skip("uv is installed system-wide")
    result = subprocess.run([str(wrapper), "validate"], env=env, capture_output=True, text=True)
    assert result.returncode == 1 and "needs uv" in json.loads(result.stdout)["error"]


def test_the_hook_and_wrappers_do_not_depend_on_one_shell():
    repo = Path(__file__).parent.parent
    # Windows runs a hook in Git Bash, or in PowerShell without it, so the hook calls uv itself, not a shell script.
    hooks = json.loads((repo / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    for event, name in (("SessionStart", "session-start"), ("PostToolUse", "post-edit"), ("Stop", "stop")):
        assert hooks[event][0]["hooks"][0]["command"] == \
            f'uv run --quiet --project "${{CLAUDE_PLUGIN_ROOT}}" course hook {name}'
    assert b"\r" not in (repo / "bin" / "course").read_bytes()  # a shell script with CRLF endings does not run
    assert "%~dp0.." in (repo / "bin" / "course.cmd").read_text(encoding="utf-8")


def test_init_offers_the_plugin_to_whoever_opens_the_course(course: Path):
    settings = json.loads((course / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert settings["enabledPlugins"] == {"course-copilot@cazoodle": True}
    marketplace = json.loads((Path(__file__).parents[1] / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert set(settings["extraKnownMarketplaces"]) == {marketplace["name"]}
    assert settings["extraKnownMarketplaces"]["cazoodle"]["source"]["source"] == "github"


def test_init_adds_the_plugin_to_claude_settings_already_there(tmp_path: Path):
    (tmp_path / ".claude").mkdir()
    settings = tmp_path / ".claude" / "settings.json"
    settings.write_text('{"permissions": {"allow": ["Bash(ls)"]}, "enabledPlugins": {"other@shop": true}}\n',
                        encoding="utf-8")
    result = ok("init", tmp_path, "--title", "Stats", "--no-git")
    assert ".claude/settings.json" in result["updated"] and ".claude/settings.json" not in result["created"]
    merged = json.loads(settings.read_text(encoding="utf-8"))
    assert merged["permissions"] == {"allow": ["Bash(ls)"]}
    assert merged["enabledPlugins"] == {"other@shop": True, "course-copilot@cazoodle": True}
    assert "cazoodle" in merged["extraKnownMarketplaces"]


def test_init_leaves_claude_settings_it_cannot_read(tmp_path: Path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text("{not json", encoding="utf-8")
    result = ok("init", tmp_path, "--title", "Stats", "--no-git")
    assert ".claude/settings.json" in result["skipped"]
    assert (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8") == "{not json"
    assert "course-copilot@cazoodle" in result["to_merge"][".claude/settings.json"]


def test_init_refuses_an_existing_course(course: Path):
    assert "already exists" in error("init", course, "--title", "Again")


def test_init_in_a_folder_of_notes_says_what_it_left_alone(tmp_path: Path):
    (tmp_path / "AGENTS.md").write_text("# My notes\n\nHouse rules.\n", encoding="utf-8")
    (tmp_path / "index.md").write_text("# Stats\n\nMy own overview.\n", encoding="utf-8")
    result = ok("init", tmp_path, "--title", "Stats", "--no-git")
    assert "AGENTS.md" in result["skipped"] and "AGENTS.md" not in result["created"]
    assert result["updated"] == ["index.md"] and "index.md" not in result["created"]
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == "# My notes\n\nHouse rules.\n"
    assert "course organize" in result["to_merge"]["AGENTS.md"] and "AGENTS.md" in result["next_step"]
    home = (tmp_path / "index.md").read_text(encoding="utf-8")
    assert home.startswith("# Stats\n\nMy own overview.\n")
    assert "### Course-wide" in home and "](text/syllabus.md)" in home and "](text/schedule.md)" in home
    assert ok("validate", "--path", tmp_path)["warnings"] == []


@pytest.mark.parametrize("preset", presets())
def test_every_preset_validates_and_can_add_each_of_its_types(tmp_path: Path, preset: str):
    ok("init", tmp_path, "--title", "Demo", "--preset", preset, "--no-git")
    shape = ok("outline", "--path", tmp_path)
    # Every preset starts with its course-wide documents, placed in a unit of their own.
    [unit] = shape["outline"]["units"]
    assert unit["title"] == "Course-wide" and unit["items"]
    assert {entry["type"] for entry in shape["files"]} == {"document"}
    assert {"document", "calendar", "credits"} <= set(shape["types"])
    # A calendar holds a term's dates, so `course add` refuses it (tested below); every other type is made from nothing.
    added = [type_name for type_name in shape["types"] if type_name != "calendar"]
    for type_name in added:
        ok("add", type_name, f"A {type_name}", "--unit", "First", "--path", tmp_path)

    payload = ok("validate", "--path", tmp_path)
    assert (payload["errors"], payload["warnings"]) == ([], [])
    assert payload["items"] == len(added) + len(unit["items"]) and payload["drafts"] == []


# ---- add, outline, homepage -------------------------------------------------------


def test_add_writes_the_heading_and_metadata_places_the_file_and_updates_the_homepage(built: Path):
    added = ok("add", "lesson", "Outliers & spread", "--unit", "Basics", "--path", built)
    # The sections a lesson has come back with it, from the conventions, for whoever writes it.
    shape = added.pop("write_with")
    assert added == {"ok": True, "id": "outliers-spread", "type": "lesson", "path": "text/outliers-spread.md",
                     "placed": "unit Basics"}
    assert shape["from"] == "conventions"
    assert [section["heading"] for section in shape["sections"]] == [
        "Why this matters", "Explanation", "Practice", "Recap", "Sources"]
    # Nothing is stored twice: the path is the id and the heading is the title. The type's required fields are blank.
    meta, body, title = read(built / INTRO)
    assert meta == {"type": "lesson", "objectives": None}
    assert title == "Intro" and body.strip() == "# Intro"

    shown = ok("outline", "--path", built)
    assert shown["outline"] == {"units": [
        {"title": "Course-wide", "items": [{"file": "syllabus.md"}]},
        {"title": "Basics", "items": [{"file": "intro.md"}, {"file": "next-steps.md"}, {"file": "outliers-spread.md"}]},
    ]}
    assert shown["unplaced"] == []
    assert [entry["id"] for entry in shown["files"]] == ["syllabus", "intro", "next-steps", "outliers-spread"]
    assert "status" not in shown["files"][0] and shown["drafts"] == []

    assert contents(built) == (
        "## Contents\n\n### Course-wide\n\n- [Stats: an \"intro\": syllabus](text/syllabus.md)\n\n"
        "### Basics\n\n- [Intro](text/intro.md)\n- [Next steps](text/next-steps.md)\n"
        "- [Outliers & spread](text/outliers-spread.md)\n"
    )


def test_add_places_a_new_file_in_a_unit_after_a_file_or_under_one(built: Path):
    assert ok("add", "lesson", "Setup", "--after", "intro", "--path", built)["placed"] == "after intro.md"
    # By id or by path, as `course outline` names it.
    assert ok("add", "quiz", "Check", "--under", NEXT, "--path", built)["placed"] == "under next-steps.md"
    assert ok("add", "quiz", "Second check", "--after", "check", "--path", built)["placed"] == "after check.md"
    assert ok("add", "lesson", "Welcome", "--unit", "Week 0", "--path", built)["placed"] == "unit Week 0"
    assert contents(built).split("### Basics\n\n")[1] == (
        "- [Intro](text/intro.md)\n"
        "- [Setup](text/setup.md)\n"
        "- [Next steps](text/next-steps.md)\n"
        "  - [Check](text/check.md)\n"
        "  - [Second check](text/second-check.md)\n"
        "\n### Week 0\n\n- [Welcome](text/welcome.md)\n"
    )
    assert ok("outline", "--path", built)["outline"]["units"][1]["items"][2] == {
        "file": "next-steps.md", "items": [{"file": "check.md"}, {"file": "second-check.md"}]}

    # Without a place it is listed under "Not placed", and nothing can be put next to it until it is placed.
    stray = ok("add", "lesson", "Stray", "--path", built)
    assert stray["placed"] == "Not placed" and "course organize" in stray["note"]
    assert contents(built).endswith("### Not placed\n\n- [Stray](text/stray.md)\n")
    assert "not in the outline" in error("add", "lesson", "Lost", "--after", "stray", "--path", built)
    assert "not in the outline" in error("add", "lesson", "Lost", "--under", "stray", "--path", built)
    assert not (built / "text" / "lost.md").exists()
    assert gaps(built, about="Not placed") == [
        "text/stray.md: listed under \"Not placed\"; put it in a unit with `course organize`"]
    ok("validate", "--path", built)


@pytest.mark.parametrize(
    "args, expected",
    [
        (["seminar", "X"], "not a type declared"),
        (["lesson", "Y", "--unit", "Basics", "--after", "intro"], "one of --unit, --after or --under"),
        (["lesson", "Y", "--after", "intro", "--under", "intro"], "one of --unit, --after or --under"),
        (["lesson", "Z", "--after", "nope"], "nothing in this course"),
        (["lesson", "Z", "--under", "nope"], "nothing in this course"),
        (["lesson", "Z", "--unit", "Not placed"], "the tool's own heading"),
        (["lesson", "X", "--id", "intro"], "already used"),
        (["lesson", "X", "--id", "Bad Id"], "not a valid id"),
        (["lesson", "X", "--id", "lab/Bad"], "not a valid id"),
        (["lesson"], "pass a TYPE and a TITLE"),
        (["calendar", "Fall term"], "a calendar holds the term's dates"),
    ],
)
def test_add_refuses_what_the_course_does_not_allow(built: Path, args: list[str], expected: str):
    before = sorted(path.name for path in (built / "text").rglob("*"))
    home = (built / "index.md").read_text(encoding="utf-8")
    assert expected in error("add", *args, "--path", built)
    assert sorted(path.name for path in (built / "text").rglob("*")) == before
    assert (built / "index.md").read_text(encoding="utf-8") == home


def test_ids_stay_unique_without_asking_the_user_to_invent_them(built: Path):
    # The same title in another unit is named after that unit; in no unit, it is numbered.
    assert ok("add", "lesson", "Intro", "--unit", "Advanced", "--path", built)["id"] == "advanced-intro"
    assert ok("add", "lesson", "Intro", "--path", built)["id"] == "intro-2"
    assert ok("add", "lesson", "Intro", "--unit", "Advanced", "--path", built)["id"] == "advanced-intro-2"
    # A title with nothing to make a slug from is named after its type; the title itself is kept.
    added = ok("add", "lesson", "统计学导论", "--unit", "Basics", "--path", built)
    assert added["id"] == "lesson-1" and added["path"] == "text/lesson-1.md"
    assert read(built / added["path"])[2] == "统计学导论"
    assert ok("add", "lesson", "概率", "--unit", "Advanced", "--path", built)["id"] == "lesson-2"
    assert ok("add", "lesson", "第3章 Sampling", "--unit", "Advanced", "--path", built)["id"] == "3-sampling"
    # An id of your own can put a file in a folder of text/: its path under text/ is its id.
    nested = ok("add", "quiz", "Starter", "--id", "lab-1/starter", "--under", "intro", "--path", built)
    assert nested["path"] == "text/lab-1/starter.md"
    assert "  - [Starter](text/lab-1/starter.md)" in contents(built)
    assert ok("links", "lab-1/starter", "--path", built)["path"] == "text/lab-1/starter.md"
    # Only the one added with no unit is left to place.
    assert gaps(built) == ["text/intro-2.md: listed under \"Not placed\"; put it in a unit with `course organize`"]


OUTLINE = """
units:
  - title: Probability
    topics: [events]
    items:
      - type: lesson
        title: Intro
        objectives: [define an event, compute a simple probability]
      - {type: lesson, title: Conditional probability, objectives: [apply Bayes' rule]}
      - {type: quiz, title: Review, covers: [conditional-probability], when: week 3, optional: true}
  - title: Inference
    items:
      - type: lesson
        title: Sampling
        id: sampling-basics
        track: honors
        items:
          - {type: quiz, title: Review, topics: [sampling]}
  - title: Basics
    items:
      - {type: lesson, title: Wrap up}
      - file: syllabus
"""


def test_a_whole_outline_is_created_in_one_call_with_its_metadata(built: Path, tmp_path_factory):
    plan = plan_file(tmp_path_factory.mktemp("plans"), OUTLINE)
    created = ok("add", "--from", plan, "--path", built)["created"]
    assert [item["path"] for item in created] == [
        "text/probability-intro.md",  # "intro" is taken by the Basics lesson, so it is named after its unit
        "text/conditional-probability.md",
        "text/review.md",
        "text/sampling-basics.md",
        "text/inference-review.md",  # "Review" repeats
        "text/wrap-up.md",
    ]
    meta, body, title = read(built / "text/conditional-probability.md")
    assert meta == {"type": "lesson", "objectives": ["apply Bayes' rule"]}
    assert title == "Conditional probability" and body.strip() == "# Conditional probability"
    # Keys that place a file stay in the outline, not in its metadata.
    assert read(built / "text/review.md")[0] == {"type": "quiz", "covers": ["conditional-probability"]}
    report = ok("validate", "--path", built)
    assert (report["warnings"], report["items"]) == ([], 9)

    # Units the course has get the items appended; new ones are added after them. A file it has can be listed
    # again, in another unit.
    assert contents(built) == (
        "## Contents\n\n### Course-wide\n\n- [Stats: an \"intro\": syllabus](text/syllabus.md)\n\n"
        "### Basics\n\n- [Intro](text/intro.md)\n- [Next steps](text/next-steps.md)\n- [Wrap up](text/wrap-up.md)\n"
        "- [Stats: an \"intro\": syllabus](text/syllabus.md)\n\n"
        "### Probability\n\nTopics: events\n\n- [Intro](text/probability-intro.md)\n"
        "- [Conditional probability](text/conditional-probability.md)\n- [Review](text/review.md) · week 3 · optional\n\n"
        "### Inference\n\n- [Sampling](text/sampling-basics.md) · track honors\n"
        "  - [Review](text/inference-review.md) · topics: sampling\n"
    )
    units = ok("outline", "--path", built)["outline"]["units"]
    assert [unit["title"] for unit in units] == ["Course-wide", "Basics", "Probability", "Inference"]
    assert [item["file"] for item in units[1]["items"]] == ["intro.md", "next-steps.md", "wrap-up.md", "syllabus.md"]
    assert units[2] == {"title": "Probability", "topics": ["events"], "items": [
        {"file": "probability-intro.md"}, {"file": "conditional-probability.md"},
        {"file": "review.md", "when": "week 3", "week": 3, "optional": True}]}
    assert units[3]["items"] == [{"file": "sampling-basics.md", "track": "honors",
                                  "items": [{"file": "inference-review.md", "topics": ["sampling"]}]}]
    assert "- [Review](text/review.md) · week 3 · optional" in contents(built)

    # From stdin, in the shape `course outline` prints, into a unit the course has.
    payload = ok("add", "--from", "-", "--path", built,
                 stdin=json.dumps({"outline": {"units": [{"title": "Basics", "items": [{"type": "lesson", "title": "Extra"}]}]}}))
    assert payload["created"][0]["path"] == "text/extra.md"
    assert ok("outline", "--path", built)["outline"]["units"][1]["items"][-1] == {"file": "extra.md"}


def test_a_bad_outline_creates_nothing_and_lists_every_problem(built: Path, tmp_path_factory):
    folder = tmp_path_factory.mktemp("plans")
    home = (built / "index.md").read_text(encoding="utf-8")
    plan = plan_file(folder, """
units:
  - title: Good
    items:
      - {type: seminar, title: Unknown type}
      - {type: lesson, title: Twice, id: twice}
      - {type: lesson, title: Again, id: twice}
      - {type: lesson, title: Fine}
      - {type: lesson}
      - {type: lesson, title: Both, file: intro}
      - {type: lesson, title: Bad id, id: Bad Id}
""")
    message = error("add", "--from", plan, "--path", built)
    for expected in ("nothing was created", "type 'seminar' is not a type declared", "id 'twice' is already used",
                     "unit 1 item 5: give it a title", "not both", "not a valid id"):
        assert expected in message, expected
    assert not (built / "text" / "twice.md").exists()

    # Problems in the outline itself are found before anything is written, too.
    plan = plan_file(folder, """
units:
  - title: Good
    items:
      - {type: lesson, title: Fine}
      - {file: nope}
      - {file: intro, optional: yes please}
  - title: Not placed
    items: []
""")
    message = error("add", "--from", plan, "--path", built)
    for expected in ("not written", "(nope.md): not a file in text/", "optional is true or false", "tool's own heading"):
        assert expected in message, expected
    assert not (built / "text" / "fine.md").exists()
    assert (built / "index.md").read_text(encoding="utf-8") == home

    assert "give nothing else with it" in error("add", "lesson", "X", "--from", plan, "--path", built)
    plan.write_text("- [unclosed", encoding="utf-8")
    assert "not valid YAML" in error("add", "--from", plan, "--path", built)
    plan.write_text("[]", encoding="utf-8")
    assert "the outline is empty" in error("add", "--from", plan, "--path", built)
    plan.write_text("just words", encoding="utf-8")
    assert "a mapping with `units:`" in error("add", "--from", plan, "--path", built)
    assert (built / "index.md").read_text(encoding="utf-8") == home


def test_homepage_keeps_hand_written_text_and_follows_the_files(built: Path):
    write_overview(built, "A course for curious people. Start with [the intro](text/intro.md).")
    home = built / "index.md"
    append(home, "\n## Notes for instructors\n\nKept as written.\n")
    assert ok("homepage", "--path", built)["changed"] is False

    # A file written by hand is listed under "Not placed"; one that is gone is dropped.
    (built / "text" / "extra.md").write_text("---\ntype: lesson\n---\n\n# Extra\n", encoding="utf-8")
    (built / NEXT).unlink()
    assert sorted(gaps(built)) == [
        "index.md: the outline lists text/next-steps.md, which does not exist",
        "text/extra.md: not in the outline; run `course homepage` to list it, then place it with `course organize`",
    ]
    assert ok("homepage", "--path", built)["changed"] is True
    assert gaps(built) == ["text/extra.md: listed under \"Not placed\"; put it in a unit with `course organize`"]
    assert ok("homepage", "--path", built)["changed"] is False

    text = home.read_text(encoding="utf-8")
    assert "A course for curious people." in text and text.endswith("\n## Notes for instructors\n\nKept as written.\n")
    assert "next-steps" not in text
    assert "### Basics\n\n- [Intro](text/intro.md)\n\n### Not placed\n\n- [Extra](text/extra.md)\n" in text

    # A homepage that lost its outline is told so, and gets it back.
    home.write_text(text.split("## Contents")[0], encoding="utf-8")
    assert gaps(built, about="Contents") == ["index.md: it has no \"## Contents\" outline; run `course homepage` to add one"]
    ok("homepage", "--path", built)
    assert "- [Extra](text/extra.md)" in contents(built)
    # Without one, the homepage is made again from course.yaml.
    home.unlink()
    assert gaps(built, about="homepage") == ["index.md: the course has no homepage; run `course homepage` to create it"]
    assert ok("homepage", "--path", built)["changed"] is True
    assert home.read_text(encoding="utf-8").startswith('---\ntype: course\ntitle: \'Stats: an "intro"\'\n---')


def test_retitling_a_file_by_its_heading_changes_its_label_in_the_outline(built: Path):
    intro = built / INTRO
    intro.write_text(intro.read_text(encoding="utf-8").replace("# Intro\n", "# Welcome to statistics\n"), encoding="utf-8")
    assert ok("homepage", "--path", built)["changed"] is True
    assert "- [Welcome to statistics](text/intro.md)" in contents(built)
    # The id stays as it was, so links and commands keep working.
    assert ok("links", "intro", "--path", built)["title"] == "Welcome to statistics"
    # A label given to a whole file is not kept: the file's heading is its one title.
    outline = ok("outline", "--path", built)["outline"]
    outline["units"][1]["items"][0]["title"] = "Another name"
    ok("organize", "-", "--path", built, stdin=json.dumps(outline))
    assert "- [Welcome to statistics](text/intro.md)" in contents(built) and "Another name" not in contents(built)


# ---- organize ---------------------------------------------------------------------


def test_outline_is_edited_and_given_back_to_organize(built: Path):
    ok("add", "quiz", "Check", "--unit", "Basics", "--path", built)
    links_before = (built / INTRO).read_text(encoding="utf-8")
    shown = ok("outline", "--path", built)
    outline = shown["outline"]
    assert outline["units"][1]["items"] == [{"file": "intro.md"}, {"file": "next-steps.md"}, {"file": "check.md"}]

    # Reorder, regroup and tag: next steps first, its quiz under it, and the intro in a week of its own.
    course_wide, basics = outline["units"]
    basics["topics"] = ["descriptive statistics"]
    basics["items"] = [{"file": "next-steps", "when": "week 1 Wed", "items": [{"file": "text/check.md", "optional": True}]}]
    outline["units"] = [
        basics,
        {"title": "Week 2", "items": [{"file": "intro.md", "when": "week 2 Mon", "track": "honors",
                                       "topics": ["mean", "median"]}]},
        course_wide,
    ]
    summary = ok("organize", "-", "--path", built, stdin=yaml.safe_dump(outline))
    assert summary["units"] == [{"title": "Basics", "files": 2}, {"title": "Week 2", "files": 1},
                                {"title": "Course-wide", "files": 1}]
    assert summary["unplaced"] == []
    assert contents(built) == (
        "## Contents\n\n### Basics\n\nTopics: descriptive statistics\n\n"
        "- [Next steps](text/next-steps.md) · week 1 Wed\n"
        "  - [Check](text/check.md) · optional\n\n"
        "### Week 2\n\n- [Intro](text/intro.md) · week 2 Mon · track honors · topics: mean, median\n\n"
        "### Course-wide\n\n- [Stats: an \"intro\": syllabus](text/syllabus.md)\n"
    )
    # Nothing was renamed, so every link still works and the files' own text is untouched.
    assert (built / INTRO).read_text(encoding="utf-8") == links_before
    assert [entry["id"] for entry in ok("outline", "--path", built)["files"]] == [
        "next-steps", "check", "intro", "syllabus"]
    assert ok("validate", "--strict", "--path", built)["warnings"] == []

    # What `course outline` gives back is what organize takes: giving it straight back changes nothing.
    again = ok("outline", "--path", built)
    assert again["outline"]["units"][0]["items"][0] == {"file": "next-steps.md", "when": "week 1 Wed", "week": 1,
                                                        "items": [{"file": "check.md", "optional": True}]}
    home = (built / "index.md").read_text(encoding="utf-8")
    ok("organize", "-", "--path", built, stdin=json.dumps(again))  # the whole payload, as printed
    assert (built / "index.md").read_text(encoding="utf-8") == home


def test_organize_keeps_assessments_in_the_files_and_derives_weeks(built: Path):
    manifest = built / "course.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("details: {}", "details: {starts: 2027-01-11}"),
                        encoding="utf-8")
    ok("add", "quiz", "Quiz 1", "--unit", "Basics", "--path", built)
    outline = ok("outline", "--path", built)["outline"]
    outline["units"][1]["items"][2].update(
        when="2027-01-24", assessment={"due": [{"at": "2027-01-31", "week": 99}], "graded": True, "points": 10})
    ok("organize", "-", "--path", built, stdin=yaml.safe_dump(outline))

    # The assessment is kept in the file's own metadata; weeks are worked out, never stored.
    meta = read(built / "text/quiz-1.md")[0]
    assert meta["assessment"] == {"due": [{"at": "2027-01-31"}], "graded": True, "points": 10}
    assert "- [Quiz 1](text/quiz-1.md) · 2027-01-24\n" in contents(built) and "week" not in contents(built)
    item = ok("outline", "--path", built)["outline"]["units"][1]["items"][2]
    assert item == {"file": "quiz-1.md", "when": "2027-01-24", "week": 2,
                    "assessment": {"due": [{"at": "2027-01-31", "week": 3}], "graded": True, "points": 10}}

    # Given without an assessment, a file keeps the one it has; given null, it loses it.
    del item["assessment"]
    ok("organize", "-", "--path", built, stdin=json.dumps(ok("outline", "--path", built)))
    outline = ok("outline", "--path", built)["outline"]
    outline["units"][1]["items"][2].pop("assessment")
    ok("organize", "-", "--path", built, stdin=json.dumps(outline))
    assert "assessment" in read(built / "text/quiz-1.md")[0]
    outline["units"][1]["items"][2]["assessment"] = None
    ok("organize", "-", "--path", built, stdin=json.dumps(outline))
    assert "assessment" not in read(built / "text/quiz-1.md")[0]
    assert "assessment" not in ok("outline", "--path", built)["outline"]["units"][1]["items"][2]

    # Without a first day, a dated when has no week; a "week N" when always has one.
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("details: {starts: 2027-01-11}", "details: {}"),
                        encoding="utf-8")
    assert "week" not in ok("outline", "--path", built)["outline"]["units"][1]["items"][2]


def test_organize_lists_every_problem_and_writes_nothing(built: Path):
    home = (built / "index.md").read_text(encoding="utf-8")
    intro = (built / INTRO).read_text(encoding="utf-8")
    outline = {"units": [
        {"title": "Basics", "items": [
            {"file": "intro", "assessment": {"graded": True}, "colour": "red"},
            {"file": "nope"},
            {"file": "next-steps", "optional": "yes", "topics": "mean"},
        ]},
        {"title": "Basics", "items": [{"file": "intro", "assessment": {"graded": False}}]},
        {"title": "Not placed", "items": []},
        {"items": []},
    ]}
    message = error("organize", "-", "--path", built, stdin=json.dumps(outline))
    for expected in ("the outline was not written", "unknown keys: colour", "(nope.md): not a file in text/",
                     "optional is true or false", "topics is a list", "another unit is already called 'Basics'",
                     "its assessment is already given", "'Not placed' is the tool's own heading",
                     "unit 4: give the unit a title"):
        assert expected in message, expected
    assert (built / "index.md").read_text(encoding="utf-8") == home
    assert (built / INTRO).read_text(encoding="utf-8") == intro
    assert "a mapping with `units:`" in error("organize", "-", "--path", built, stdin="units: []\n")
    assert "not valid YAML" in error("organize", "-", "--path", built, stdin="units: [unclosed\n")


def test_files_left_out_of_the_outline_are_listed_as_not_placed(built: Path):
    placed = ok("organize", "-", "--path", built,
                stdin="units:\n  - title: Basics\n    items:\n      - file: text/intro.md\n")
    assert placed == {"ok": True, "units": [{"title": "Basics", "files": 1}],
                      "unplaced": ["next-steps.md", "syllabus.md"]}
    assert contents(built).endswith(
        "### Basics\n\n- [Intro](text/intro.md)\n\n### Not placed\n\n"
        "- [Next steps](text/next-steps.md)\n- [Stats: an \"intro\": syllabus](text/syllabus.md)\n")
    shown = ok("outline", "--path", built)
    assert shown["unplaced"] == ["next-steps.md", "syllabus.md"]
    assert [entry["id"] for entry in shown["files"]] == ["intro", "next-steps", "syllabus"]
    assert sorted(gaps(built, about="Not placed")) == [
        "text/next-steps.md: listed under \"Not placed\"; put it in a unit with `course organize`",
        "text/syllabus.md: listed under \"Not placed\"; put it in a unit with `course organize`",
    ]
    # A file placed later leaves "Not placed"; a new file not placed joins the end of it.
    ok("add", "lesson", "Later", "--path", built)
    assert ok("outline", "--path", built)["unplaced"] == ["next-steps.md", "syllabus.md", "later.md"]
    ok("organize", "-", "--path", built,
       stdin="units:\n  - title: Basics\n    items: [{file: intro}, {file: next-steps}, {file: syllabus}]\n")
    assert ok("outline", "--path", built)["unplaced"] == ["later.md"]


def test_organize_can_divide_a_paged_file_into_parts(built: Path):
    handouts = built / "text" / "handouts.md"
    handouts.write_text("---\ntype: lesson\n---\n\n# Handouts\n\n## Page 1\n\nMeans.\n\n"
                        "## Page 2\n\nMedians.\n", encoding="utf-8")
    outline = {"units": [{"title": "Basics", "items": [
        {"file": "handouts", "parts": [{"title": "Means", "page": 1, "when": "week 1"},
                                       {"title": "Medians", "page": 5}]}]}]}
    assert "'handouts.md' has no page 5" in error("organize", "-", "--path", built, stdin=json.dumps(outline))
    outline["units"][0]["items"][0]["parts"][1]["page"] = 2
    ok("organize", "-", "--path", built, stdin=json.dumps(outline))
    assert ("- [Handouts](text/handouts.md)\n  - [Means](text/handouts.md#page-1) · week 1\n"
            "  - [Medians](text/handouts.md#page-2)\n") in contents(built)
    assert ok("outline", "--path", built)["outline"]["units"][0]["items"][0]["parts"] == [
        {"title": "Means", "page": 1, "when": "week 1", "week": 1}, {"title": "Medians", "page": 2}]
    assert gaps(built, about="does not exist") == []


# ---- a course's own vocabulary ----------------------------------------------------


def test_a_course_defines_its_own_types_and_details(course: Path):
    (course / "course.yaml").write_text(
        "title: Case method\n"
        "details: {institution: Example University, starts: 2027-01-11, instructors: [{name: A. Lee}]}\n"
        "types:\n"
        "  reading: {required: [pages]}\n"
        "  case-study:\n"  # no options at all
        "  document: {required: [owner]}\n"  # a built-in type, declared to give it required fields
        "custom: {term: Spring}\n",
        encoding="utf-8",
    )
    assert ok("validate", "--path", course)["errors"] == []
    reading = ok("add", "reading", "Chapter 3", "--unit", "Markets", "--path", course)
    ok("add", "case-study", "Airline fares", "--unit", "Markets", "--path", course)
    assert reading["path"] == "text/chapter-3.md"
    assert read(course / reading["path"])[0] == {"type": "reading", "pages": None}
    assert "not a type declared" in error("add", "lesson", "Old type", "--path", course)

    # Required fields wait while a file is a placeholder, with nothing under its heading; the syllabus has its sections.
    assert gaps(course, about="required") == ["text/syllabus.md: 'owner' is required for type 'document'"]
    append(course / reading["path"], "\nPricing under uncertainty.\n")
    assert sorted(gaps(course, about="required")) == [
        "text/chapter-3.md: 'pages' is required for type 'reading'",
        "text/syllabus.md: 'owner' is required for type 'document'",
    ]
    # A stub waiting for material waits too.
    set_meta(course / reading["path"], pending="the scanned chapter from the course pack")
    assert gaps(course, about="required") == ["text/syllabus.md: 'owner' is required for type 'document'"]
    set_meta(course / reading["path"], pending=None, pages="45-60", difficulty="hard")  # extra fields are fine
    set_meta(course / SYLLABUS, owner="A. Lee")
    assert gaps(course, about="required") == []
    assert ok("outline", "--path", course)["types"] == ["reading", "case-study", "document", "calendar", "credits"]
    # Statuses are gone: a course.yaml that still declares them is told so.
    manifest = course / "course.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + "statuses: [idea, written]\n", encoding="utf-8")
    assert any("statuses: Extra inputs are not permitted" in line for line in problems(course))


# ---- validate ---------------------------------------------------------------------


def leftover_template(course: Path) -> None:
    manifest = course / "course.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("  quiz:\n", "  quiz:\n    template: templates/quiz.md\n"),
                        encoding="utf-8")


def nested_without_metadata(course: Path) -> None:
    (course / "text" / "lab-1").mkdir()
    (course / "text" / "lab-1" / "starter.md").write_text("# Starter\n", encoding="utf-8")


@pytest.mark.parametrize(
    "break_it, expected",
    [
        (lambda c: (c / INTRO).write_text("# Just text\n", encoding="utf-8"), f"{INTRO}: no metadata block"),
        (lambda c: (c / INTRO).write_text("---\ntype: [lesson\n---\n# X\n", encoding="utf-8"),
         f"{INTRO}: invalid metadata block"),
        (lambda c: set_meta(c / INTRO, type="seminar"), "type 'seminar' is not a type declared"),
        (lambda c: set_meta(c / INTRO, references="intro-stats"), "references must be a list"),
        (leftover_template, "course.yaml: types.quiz.template: Extra inputs are not permitted"),
        (nested_without_metadata, "text/lab-1/starter.md: no metadata block"),
        (lambda c: set_meta(c / SYLLABUS, type="policy"), f"{SYLLABUS}: type 'policy' is not a type declared"),
    ],
)
def test_validate_reports_what_is_wrong(built: Path, break_it, expected: str):
    break_it(built)
    errors = problems(built)
    assert any(expected in line for line in errors), errors


def test_gaps_in_a_course_are_warnings_that_fail_only_when_strict(built: Path):
    # An imported or half-drafted file is incomplete, not broken: blank required fields and links to
    # files not written yet are reported without failing, so work can go on.
    append(built / INTRO, "\nThe mean, and [x](missing.md).\n")
    assert gaps(built) == [
        f"{INTRO}: 'objectives' is required for type 'lesson'",
        f"{INTRO}: link to 'missing.md' does not exist",
    ]
    result, payload = run("validate", "--strict", "--path", built)
    assert result.exit_code == 1 and payload["ok"] is False and len(payload["warnings"]) == 2
    set_meta(built / INTRO, objectives=["Explain the mean"])
    (built / INTRO).write_text((built / INTRO).read_text(encoding="utf-8").replace("[x](missing.md)", "spread"), encoding="utf-8")
    assert ok("validate", "--strict", "--path", built)["warnings"] == []


def test_a_course_without_its_context_or_style_is_told_so(built: Path):
    (built / "context.md").unlink()
    (built / "style.md").unlink()
    assert gaps(built) == [
        "context.md: missing; every course has one, read before anything else (see AGENTS.md)",
        "style.md: missing; every course has one, read before anything else (see AGENTS.md)",
    ]


def test_media_holds_what_the_text_links_to_and_is_not_content(built: Path):
    # Starter code, data and pictures sit under media/. The tool leaves them alone, markdown inside included,
    # and checks links into them.
    starter = built / "media" / "intro" / "starter"
    starter.mkdir(parents=True)
    (starter / "README.md").write_text("# Starter\n\nNo metadata, [a link nowhere](nope.md).\n", encoding="utf-8")
    (starter / "main.py").write_text("print('hi')\n", encoding="utf-8")
    set_meta(built / INTRO, objectives=["Run the starter"])
    append(built / INTRO, "\nGet [the starter](../media/intro/starter/main.py) and [the notes](../media/intro/starter/).\n")
    report = ok("validate", "--strict", "--path", built)
    assert report["items"] == 3
    assert [entry["id"] for entry in ok("outline", "--path", built)["files"]] == ["syllabus", "intro", "next-steps"]
    # Reordering moves nothing, so the links keep working.
    ok("organize", "-", "--path", built, stdin="units:\n  - {title: Basics, items: [{file: next-steps}, {file: intro}]}\n"
                                              "  - {title: Course-wide, items: [{file: syllabus}]}\n")
    assert ok("validate", "--strict", "--path", built)["warnings"] == []


def test_links_that_leave_the_course_repo_are_flagged(built: Path, tmp_path_factory):
    # A picture linked where it lies, such as in the reference library, works on one machine only:
    # the course should keep its own copy under media/.
    outside = tmp_path_factory.mktemp("library") / "figure.png"
    outside.write_bytes(b"png")
    target = Path(os.path.relpath(outside, (built / INTRO).parent)).as_posix()
    append(built / INTRO, f"\n![a figure]({target})\n")
    [warning] = gaps(built, about="outside")
    assert warning.startswith(f"{INTRO}: link to '{target}' leads outside the course repo") and "media/" in warning
    # Once it is copied in, the link is fine.
    (built / "media" / "figure.png").write_bytes(b"png")
    (built / INTRO).write_text((built / INTRO).read_text(encoding="utf-8").replace(target, "../media/figure.png"),
                               encoding="utf-8")
    assert gaps(built, about="outside") == []


def test_a_link_with_a_space_in_its_target_is_flagged(built: Path):
    (built / "media" / "my plot.png").write_bytes(b"png")
    set_meta(built / INTRO, objectives=["Read a plot"])
    append(built / INTRO, "\n![plot](../media/my plot.png)\n\n```\n[in code](a b.md)\n```\n")
    assert gaps(built, about="space") == [
        f"{INTRO}: link to '../media/my plot.png' has a space in its target, so markdown does not read it as a link; "
        "write each space as %20 or put the target in <...>"]
    (built / INTRO).write_text((built / INTRO).read_text(encoding="utf-8").replace(
        "(../media/my plot.png)", "(<../media/my plot.png>)"), encoding="utf-8")
    assert ok("validate", "--strict", "--path", built)["warnings"] == []


def test_id_and_title_come_from_the_path_and_the_heading(built: Path):
    # Lines left over from courses made before are accepted while they agree...
    set_meta(built / INTRO, id="intro", title="Intro")
    assert ok("validate", "--strict", "--path", built)["warnings"] == []
    # ...and warned about, not failed, when they do not: the path and heading decide.
    set_meta(built / INTRO, id="welcome")
    assert gaps(built, about="remove the") == [
        f"{INTRO}: the metadata block says id 'welcome' but the path makes it 'intro'; the path is the id, "
        "so remove the `id` line",
    ]
    assert ok("outline", "--path", built)["files"][1]["id"] == "intro"
    # With no heading, the title falls back to the metadata, then to the id, with a warning.
    meta, body, _ = read(built / NEXT)
    (built / NEXT).write_text(frontmatter.join(meta, body.replace("# Next steps", "Text without a heading.")),
                              encoding="utf-8")
    assert gaps(built, about="no title") == [f"{NEXT}: no title; start the text with a `# heading`"]
    assert ok("outline", "--path", built)["files"][2]["title"] == "next-steps"
    set_meta(built / NEXT, title="Next steps")
    assert gaps(built, about="no title") == []
    assert ok("outline", "--path", built)["files"][2]["title"] == "Next steps"


def test_validate_accepts_what_it_should(built: Path):
    set_meta(built / INTRO, objectives=["Explain the mean"], minutes=20, references=["intro-stats"])
    append(built / INTRO,
           "\nSee [next](next-steps.md#recap), [the syllabus](syllabus.md), [home](../index.md) and "
           "<https://example.com/a.md>.\n\n```\n[not a link](missing.md)\n```\n")
    payload = ok("validate", "--strict", "--path", built / "text")  # found from a subfolder
    assert payload["warnings"] == [] and payload["items"] == 3 and payload["drafts"] == []


@pytest.mark.parametrize(
    "manifest, expected",
    [
        ("title: Demo\ntypes: {lesson: {}}\ntypo_key: 1\n", "typo_key"),
        ("types: {lesson: {}}\n", "title"),
        ("title: Demo\n", "types"),
        ("title: Demo\ntypes: {document: {}, credits: {}}\n", "at least one content type"),
        ("title: Demo\ntypes: {Bad Name: {}}\n", "types"),
        ("title: Demo\ntypes: {lesson: {}}\nstatuses: [planned, draft]\n", "statuses: Extra inputs are not permitted"),
        ("title: Demo\ntypes: {lesson: {}}\nlevels: [module]\n", "levels"),  # folder levels are gone
        ("schema_version: 1\ntitle: Demo\ntypes: {lesson: {}}\n", "schema_version"),
        ("title: Demo\ntypes: {lesson: {}}\ndetails: [a, b]\n", "details"),
        ("title: [unclosed\n", "invalid YAML"),
    ],
)
def test_validate_reports_manifest_problems(course: Path, manifest: str, expected: str):
    (course / "course.yaml").write_text(manifest, encoding="utf-8")
    errors = problems(course)
    assert any(expected in line for line in errors), errors
    assert "run `course validate`" in error("outline", "--path", course)


def test_validate_warns_when_a_title_is_written_two_ways(built: Path):
    set_meta(built / INTRO, title="Introduction")  # the heading still says "Intro"
    set_meta(built / NEXT, title="**next**  STEPS")  # emphasis, spacing and case do not count
    manifest = built / "course.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace('title: "Stats: an \\"intro\\""', "title: Statistics"),
                        encoding="utf-8")
    ok("homepage", "--path", built)
    report = ok("validate", "--path", built)
    assert report["warnings"] == [
        f"{INTRO}: the heading says 'Intro' but the metadata block says title 'Introduction'; "
        "the heading is the title, so remove the `title` line",
        "index.md: the title is 'Stats: an \"intro\"' but course.yaml says 'Statistics'; make them agree",
    ]


def test_a_course_builds_a_kind_its_own_way_in_style_md(built: Path):
    style = built / "style.md"
    style.write_text(style.read_text(encoding="utf-8") + "\n### Lesson\n\n- **Hook**: a question to open with.\n"
                     "- **Worked example**\n", encoding="utf-8")
    added = ok("add", "lesson", "More", "--unit", "Basics", "--path", built)
    assert added["write_with"] == {"from": "style.md", "sections": [
        {"heading": "Hook", "holds": "a question to open with."}, {"heading": "Worked example"}]}
    # Kinds it does not list keep the conventions'.
    assert ok("add", "quiz", "Check", "--unit", "Basics", "--path", built)["write_with"]["from"] == "conventions"


def test_the_conventions_are_printed_whole_or_by_section():
    whole = ok("conventions")["markdown"]
    assert whole.startswith("# Conventions") and "## Kinds of file" in whole and "### Lab" in whole
    lab = ok("conventions", "--section", "lab")["markdown"]
    assert lab.startswith("### Lab\n") and "**What to hand in**" in lab and "### Assignment" not in lab
    # A heading inside an example is not a section.
    assert "no section 'Description'" in error("conventions", "--section", "Description")


def test_a_type_without_a_template_starts_with_its_heading(built: Path):
    added = ok("add", "document", "Late work policy", "--unit", "Course-wide", "--path", built)
    assert (built / added["path"]).read_text(encoding="utf-8") == (
        "---\ntype: document\n---\n\n# Late work policy\n")
    assert "- [Late work policy](text/late-work-policy.md)" in contents(built).split("### Basics")[0]


def test_validate_outside_a_course_fails(tmp_path: Path):
    assert "no course.yaml" in error("validate", "--path", tmp_path)


def test_usage_errors_are_json_like_every_other_error(built: Path):
    for args, expected in (
        (["add", "lesson", "X", "--nope"], "No such option"),
        (["organize"], "Missing argument"),
        (["move", "intro"], "No such command"),  # gone: order lives in the outline
        (["refs", "add"], "Missing argument"),
        (["frobnicate"], "No such command"),
        (["init", built / "x", "--title", "T", "--preset", "nope"], "Invalid value"),
    ):
        result, payload = run(*args)
        assert result.exit_code == 2 and payload["ok"] is False and expected in payload["error"], result.output
        assert "course" in payload["usage"] and "--help" in payload["help"]
    # Help and the version are for people, and stay as they are.
    assert "Usage: course" in CliRunner().invoke(main, ["--help"]).output
    assert CliRunner().invoke(main, ["--version"]).exit_code == 0


def test_outline_can_carry_metadata_and_says_when_it_is_incomplete(built: Path):
    set_meta(built / INTRO, objectives=["define a mean"])
    shown = ok("outline", "--meta", "--path", built)
    assert "problems" not in shown
    intro = shown["files"][1]
    assert intro["meta"] == {"objectives": ["define a mean"]} and "status" not in intro
    assert "meta" not in ok("outline", "--path", built)["files"][1]

    (built / NEXT).write_text("no metadata block at all\n", encoding="utf-8")
    shown = ok("outline", "--path", built)
    assert shown["problems"] == 1 and "course validate" in shown["note"]


def test_messages_say_what_to_do_next(built: Path, tmp_path_factory):
    assert "course init" in error("outline", "--path", tmp_path_factory.mktemp("empty"))
    assert "course outline" in error("add", "lesson", "X", "--after", "nope", "--path", built)
    note = ok("add", "lesson", "Stray", "--path", built)["note"]
    assert "Not placed" in note and "course organize" in note and "--unit" in note
    assert "note" not in ok("add", "lesson", "Placed", "--unit", "Basics", "--path", built)


def test_schema_describes_the_settings_file():
    result, payload = run("schema")  # the output is the schema itself, with no "ok" wrapper
    assert result.exit_code == 0
    assert {"details", "types", "custom"} <= set(payload["properties"]) and "statuses" not in payload["properties"]
    assert "levels" not in payload["properties"]
    assert payload["properties"]["schema_version"]["const"] == 2


# ---- links ------------------------------------------------------------------------


def test_links_work_in_both_directions_and_cover_the_files_at_the_top(built: Path):
    set_meta(built / INTRO, references=["intro-stats"])
    append(built / INTRO, "\nThen [next](next-steps.md). See the [syllabus](syllabus.md).\n")
    append(built / SYLLABUS, "\nStart with the [intro](intro.md).\n")

    entry = ok("links", "intro", "--path", built)
    assert entry["links_to"] == [NEXT, SYLLABUS]
    assert entry["linked_from"] == [SYLLABUS]
    assert entry["references"] == ["intro-stats"]
    assert ok("links", NEXT, "--path", built)["linked_from"] == [INTRO]  # looked up by path
    assert ok("links", "syllabus", "--path", built)["linked_from"] == [INTRO]

    assert [e["id"] for e in ok("links", "--path", built)["files"]] == [
        "syllabus", "intro", "next-steps", "index", "context", "style"]

    # The homepage counts for what its own text links to, not for its outline, which lists every file.
    write_overview(built, "Begin with [the intro](text/intro.md).")
    append(built / "context.md", "\nThe course starts with [the intro](text/intro.md).\n")
    assert ok("links", "index", "--path", built)["links_to"] == [INTRO]
    assert ok("links", "intro", "--path", built)["linked_from"] == [SYLLABUS, "index.md", "context.md"]
    assert ok("links", "next-steps", "--path", built)["linked_from"] == [INTRO]
    assert ok("links", "--ref", "intro-stats", "--path", built)["used_by"] == [
        {"id": "intro", "title": "Intro", "path": INTRO}]
    assert "nothing in this course" in error("links", "nope", "--path", built)


def test_validate_checks_links_to_folders_pictures_and_from_the_files_at_the_top(built: Path):
    append(built / INTRO, "\n![plot](../media/plot.png) and the [labs](../media/labs/).\n"
                          "An [anchor](#recap), a [site](https://example.com/x.md) and [mail](mailto:a@example.com) are fine.\n")
    write_overview(built, "See [the old intro](text/gone.md).")
    append(built / "style.md", "\nAn exemplar: [the intro](text/intro.md), and [one that left](text/left.md).\n")
    found = gaps(built, about="link to")
    assert sorted(found) == [
        "index.md: link to 'text/gone.md' does not exist",
        "style.md: link to 'text/left.md' does not exist",
        f"{INTRO}: link to '../media/labs/' does not exist",
        f"{INTRO}: link to '../media/plot.png' does not exist",
    ]
    # The hook watches the files at the top too, and tells each only about its own links, without blocking.
    for edited, mine, other in (("index.md", "gone.md", "plot.png"), ("style.md", "left.md", "gone.md")):
        event = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(built / edited)}})
        result, payload = run("hook", "post-edit", stdin=event)
        context = payload["hookSpecificOutput"]["additionalContext"]
        assert result.exit_code == 0 and mine in context and other not in context
    (built / "media" / "labs").mkdir()
    (built / "media" / "plot.png").write_bytes(b"png")
    assert sorted(gaps(built, about="link to")) == [
        "index.md: link to 'text/gone.md' does not exist", "style.md: link to 'text/left.md' does not exist"]


# ---- adopt ------------------------------------------------------------------------


@pytest.fixture
def notes(tmp_path_factory) -> Path:
    """Notes as people keep them: loose names, links between files, a picture, a hidden file."""
    folder = tmp_path_factory.mktemp("notes")
    unit = folder / "2 Probability"
    (unit / "img").mkdir(parents=True)
    (unit / "img" / "venn.png").write_bytes(b"png")
    (unit / ".obsidian").write_text("private", encoding="utf-8")
    (unit / "README.md").write_text("# Probability basics\n\nWhat this part covers. Start with [events](1_events.md).\n",
                                    encoding="utf-8")
    (unit / "1_events.md").write_text(
        "# Events\n\n![venn](img/venn.png) Then [Bayes](<10 bayes rule.md>) or the [overview](../loose-note.md).\n",
        encoding="utf-8")
    (unit / "2-independence.markdown").write_text("---\ntitle: Independent events\ntags: [core]\nstatus: old\n---\nBody only.\n",
                                                  encoding="utf-8")
    (unit / "10 bayes rule.md").write_text("Back to [events](1_events.md#top).\n", encoding="utf-8")
    (folder / "loose-note.md").write_text("# Overview of everything\n\nSee [events](<2 Probability/1_events.md>).\n",
                                          encoding="utf-8")
    return folder


def test_adopt_turns_notes_into_course_content_with_working_links(built: Path, notes: Path):
    result = ok("adopt", notes / "2 Probability", notes / "loose-note.md", "--type", "lesson", "--path", built)
    assert [(item["id"], item["type"], item["path"]) for item in result["adopted"]] == [
        ("probability-basics", "document", "text/probability-basics.md"),  # the folder's README
        ("events", "lesson", "text/events.md"),
        ("independent-events", "lesson", "text/independent-events.md"),
        ("bayes-rule", "lesson", "text/bayes-rule.md"),
        ("overview-of-everything", "lesson", "text/overview-of-everything.md"),
    ]
    assert result["assets"] == [{"from": str(notes / "2 Probability" / "img" / "venn.png"),
                                 "to": "media/probability-basics/img/venn.png"}]
    assert result["originals"] == "left in place" and (notes / "loose-note.md").is_file()
    assert "Not placed" in result["note"]
    assert ok("validate", "--path", built)["errors"] == []
    assert other_gaps(built) == [
        "text/overview-of-everything.md: listed under \"Not placed\"; put it in a unit with `course organize`"]

    # The folder became a unit named after its README, in name order, README first.
    assert contents(built).split("### Probability basics\n\n")[1] == (
        "- [Probability basics](text/probability-basics.md)\n- [Events](text/events.md)\n"
        "- [Independent events](text/independent-events.md)\n- [Bayes rule](text/bayes-rule.md)\n\n"
        "### Not placed\n\n- [Overview of everything](text/overview-of-everything.md)\n")

    text = built / "text"
    meta, body, title = read(text / "probability-basics.md")
    assert meta == {"type": "document"} and title == "Probability basics"
    assert "[events](events.md)" in body
    events = (text / "events.md").read_text(encoding="utf-8")
    assert "![venn](../media/probability-basics/img/venn.png)" in events
    assert "[Bayes](bayes-rule.md)" in events and "[overview](overview-of-everything.md)" in events
    assert "[events](events.md#top)" in (text / "bayes-rule.md").read_text(encoding="utf-8")
    assert "[events](events.md)" in (text / "overview-of-everything.md").read_text(encoding="utf-8")
    assert ok("links", "events", "--path", built)["linked_from"] == [
        "text/probability-basics.md", "text/bayes-rule.md", "text/overview-of-everything.md"]

    # A note keeps its own metadata, whatever it is, and gains its type's required fields.
    # A title it had only in its metadata becomes its heading.
    meta, body, title = read(text / "independent-events.md")
    assert meta == {"type": "lesson", "objectives": None, "tags": ["core"], "status": "old"}  # its own status kept as is
    assert body.strip() == "# Independent events\n\nBody only." and title == "Independent events"
    assert not (built / "media/probability-basics/.obsidian").exists()


def test_adopt_can_move_the_originals_and_place_notes_in_a_unit_or_after_a_file(built: Path, notes: Path):
    result = ok("adopt", notes / "2 Probability" / "1_events.md", "--type", "lesson", "--unit", "Basics",
                "--move", "--path", built)
    assert result["adopted"][0]["path"] == "text/events.md" and "note" not in result
    assert not (notes / "2 Probability" / "1_events.md").exists()
    # Files it links to but was not asked to adopt stay where they are, and are pointed out.
    assert {entry["link"] for entry in result["links_outside_the_course"]} == {"img/venn.png", "10 bayes rule.md",
                                                                               "../loose-note.md"}
    assert contents(built).split("### Basics\n\n")[1].startswith(
        "- [Intro](text/intro.md)\n- [Next steps](text/next-steps.md)\n- [Events](text/events.md)\n")

    # A file goes after another, and several go after it in the order given.
    ok("adopt", notes / "loose-note.md", notes / "2 Probability" / "10 bayes rule.md", "--type", "lesson",
       "--after", "intro", "--path", built)
    assert [item["file"] for item in ok("outline", "--path", built)["outline"]["units"][1]["items"]] == [
        "intro.md", "overview-of-everything.md", "bayes-rule.md", "next-steps.md", "events.md"]

    # Given --unit, a folder's files go in that unit, not one of their own.
    ok("adopt", notes / "2 Probability", "--type", "lesson", "--unit", "Week 2", "--move", "--path", built)
    assert [path.name for path in (notes / "2 Probability").iterdir()] == [".obsidian"]  # never touched
    week = ok("outline", "--path", built)["outline"]["units"][-1]
    assert week["title"] == "Week 2" and [item["file"] for item in week["items"]] == [
        "probability-basics.md", "independent-events.md", "week-2-bayes-rule.md"]
    assert ok("validate", "--path", built)["errors"] == []


def test_adopt_refuses_what_it_cannot_place(built: Path, notes: Path):
    home = (built / "index.md").read_text(encoding="utf-8")
    message = error("adopt", notes / "2 Probability", notes / "nope.md", built / INTRO, built, "--type", "lesson",
                    "--path", built)
    for expected in ("nothing was adopted", "no such file", "already part of the course", "course organize",
                     "holds the course repo itself"):
        assert expected in message, expected
    assert not (built / "text" / "events.md").exists() and not (built / "media" / "probability-basics").exists()
    assert (built / "index.md").read_text(encoding="utf-8") == home
    assert "not a type declared" in error("adopt", notes / "loose-note.md", "--type", "module", "--path", built)
    assert "not both" in error("adopt", notes / "loose-note.md", "--type", "lesson", "--unit", "Basics",
                               "--after", "intro", "--path", built)
    assert "nothing in this course" in error("adopt", notes / "loose-note.md", "--type", "lesson", "--after", "nope",
                                             "--path", built)


def test_a_folder_of_notes_in_subfolders_is_one_unit_and_keeps_its_attachments(built: Path, notes: Path):
    unit = notes / "2 Probability"
    (unit / "deep").mkdir()
    (unit / "deep" / "more.md").write_text("# More\n\nSee [the data](data.csv).\n", encoding="utf-8")
    (unit / "deep" / "data.csv").write_text("x\n1\n", encoding="utf-8")
    result = ok("adopt", unit, "--type", "lesson", "--path", built)
    assert [item["id"] for item in result["adopted"]] == [
        "probability-basics", "events", "independent-events", "bayes-rule", "more"]
    assert {asset["to"] for asset in result["assets"]} == {"media/probability-basics/img/venn.png",
                                                           "media/probability-basics/deep/data.csv"}
    assert "[the data](../media/probability-basics/deep/data.csv)" in (built / "text/more.md").read_text(encoding="utf-8")
    assert [item["file"] for item in ok("outline", "--path", built)["outline"]["units"][-1]["items"]] == [
        "probability-basics.md", "events.md", "independent-events.md", "bayes-rule.md", "more.md"]
    # The one note it links to that was not adopted stays where it is, and is pointed out.
    [outside] = result["links_outside_the_course"]
    assert (outside["file"], outside["link"]) == ("text/events.md", "../loose-note.md")
    target = Path(os.path.relpath((notes / "loose-note.md").resolve(), (built / "text").resolve())).as_posix()
    assert other_gaps(built) == [f"text/events.md: link to '{target}' leads outside the course repo; copy what it points at "
                           "into media/ (a library figure with `course refs use`) and link to that"]


# ---- import -----------------------------------------------------------------------


@pytest.fixture
def old_course(tmp_path_factory) -> Path:
    """A course as universities keep them: a deck, a Word handout, a PDF and a web page."""
    import io

    import docx
    from PIL import Image
    from pptx import Presentation
    from pptx.util import Inches
    from test_refs import make_pdf

    folder = tmp_path_factory.mktemp("old") / "STAT 101"
    (folder / "Week 1").mkdir(parents=True)
    picture = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(picture, "PNG")
    picture.seek(0)
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Why we sample"
    slide.shapes.add_picture(picture, Inches(1), Inches(1))
    slide.notes_slide.notes_text_frame.text = "Ask who has taken a survey."
    deck.save(folder / "Week 1" / "Lecture 01 - Sampling.pptx")

    handout = docx.Document()
    handout.add_heading("Lab 1: Drawing samples", 1)
    handout.add_paragraph("Load the data", style="List Number")
    handout.save(folder / "Week 1" / "lab1.docx")

    (folder / "Week 1" / "hw1.pdf").write_bytes(make_pdf(["Homework 1: compute a sample mean."]))
    (folder / "Week 1" / "notes.html").write_text("<html><body><h1>Reading notes</h1><p>Read chapter 2.</p></body></html>",
                                                  encoding="utf-8")
    (folder / "Week 1" / "data.csv").write_text("x\n1\n", encoding="utf-8")
    (folder / "old.doc").write_bytes(b"binary")
    return folder


def test_adopt_converts_slides_word_pdf_and_html_and_keeps_the_originals(built: Path, old_course: Path):
    result = ok("adopt", old_course / "Week 1", "--type", "lesson", "--path", built)
    by_id = {item["id"]: item for item in result["adopted"]}
    assert list(by_id) == ["hw1", "lab-1-drawing-samples", "lecture-01-sampling", "reading-notes"]
    assert result["assets"] == [{"from": str(old_course / "Week 1" / "data.csv"), "to": "media/week-1/data.csv"}]
    report = ok("validate", "--path", built)
    assert (report["errors"], [w for w in report["warnings"] if "is required for type" not in w]) == ([], [])
    assert [item["file"] for item in ok("outline", "--path", built)["outline"]["units"][-1]["items"]] == [
        "hw1.md", "lab-1-drawing-samples.md", "lecture-01-sampling.md", "reading-notes.md"]

    # A deck: named by its file, slide text and speaker notes as the body, the deck under raw/ and its picture
    # under media/.
    deck = by_id["lecture-01-sampling"]
    meta, body, title = read(built / deck["path"])
    assert title == "Lecture 01 Sampling" and "status" not in meta and meta["objectives"] is None
    assert meta["original"] == "../raw/lecture-01-sampling/Lecture 01 - Sampling.pptx"  # linked from the file
    assert "imported" not in meta and "by" not in meta  # where it came from, never what converted it
    assert "## Slide 1: Why we sample" in body and "Ask who has taken a survey." in body
    assert (built / "text" / meta["original"]).is_file()
    [picture] = deck["pictures"]
    assert picture.startswith("media/lecture-01-sampling/") and (built / picture).read_bytes()

    # A Word document: named by its first heading, with its structure kept.
    meta, body, title = read(built / by_id["lab-1-drawing-samples"]["path"])
    assert title == "Lab 1: Drawing samples" and "1. Load the data" in body
    assert meta["original"] == "../raw/lab-1-drawing-samples/lab1.docx"
    assert "## Page 1" in (built / by_id["hw1"]["path"]).read_text(encoding="utf-8")
    assert "Read chapter 2." in (built / by_id["reading-notes"]["path"]).read_text(encoding="utf-8")

    message = error("adopt", old_course / "old.doc", old_course / "Week 1" / "data.csv", "--type", "lesson", "--path", built)
    assert "save it as .docx" in message and "course adopt - --origin" in message


CAPTIONS = """1
00:00:01,000 --> 00:00:04,000
Welcome back.

2
00:03:20,000 --> 00:03:24,000
Now, confidence intervals.
"""


def test_a_recorded_lecture_comes_in_as_a_timed_transcript(built: Path, tmp_path_factory):
    folder = tmp_path_factory.mktemp("recordings")
    captions = folder / "week-3-lecture.srt"
    captions.write_text(CAPTIONS, encoding="utf-8")
    video = "https://www.youtube.com/watch?v=xyz789"
    adopted = ok("adopt", captions, "--type", "lesson", "--unit", "Basics", "--recording", video, "--path", built)
    [item] = adopted["adopted"]
    meta, body, title = read(built / item["path"])
    assert title == "Week 3 lecture"
    assert (meta["url"], meta["original"]) == (video, f"../raw/{item['id']}/week-3-lecture.srt")
    assert "imported" not in meta
    assert body.lstrip().startswith("# Week 3 lecture\n\n## 00:01\n\n[Play from 00:01](https://www.youtube.com/watch?v=xyz789&t=1s)\n\nWelcome back.")
    assert "## 03:20" in body and "&t=200s" in body
    assert (built / "text" / meta["original"]).is_file()

    # Without a URL the transcript still comes in, just without links to the moment.
    plain = ok("adopt", captions, "--type", "lesson", "--unit", "Basics", "--path", built)["adopted"][0]
    assert plain["id"] == "basics-week-3-lecture"
    assert "Play from" not in (built / plain["path"]).read_text(encoding="utf-8")

    # --recording describes one caption file, and must be a URL.
    assert "one caption file" in error("adopt", captions, captions, "--type", "lesson", "--recording", video, "--path", built)
    assert "http or https" in error("adopt", captions, "--type", "lesson", "--recording", "lecture.mp4", "--path", built)

    # A recording found in an adopted folder is kept with the rest, and named in the result so the user can
    # decide whether to keep it there or host it and link to it.
    week = folder / "Week 4"
    week.mkdir()
    (week / "notes.md").write_text("# Notes\n", encoding="utf-8")
    (week / "lecture.mp4").write_bytes(b"video")
    result = ok("adopt", week, "--type", "lesson", "--path", built)
    assert result["recordings"] == ["media/week-4/lecture.mp4"]

    # In an import plan, the recording's URL is the entry's url.
    plan = plan_file(folder, "units:\n  - title: Basics\n    items:\n"
                             f"      - {{type: lesson, title: Replay, source: '{captions.as_posix()}', url: '{video}'}}\n")
    created = ok("add", "--from", plan, "--path", built)["created"][0]
    meta, body = frontmatter.split((built / created["path"]).read_text(encoding="utf-8"))
    assert meta["url"] == video and "[Play from 03:20]" in body
    assert meta["original"] == f"../raw/{created['id']}/week-3-lecture.srt"


def test_a_whole_course_of_mixed_material_is_imported_from_one_plan(built: Path, old_course: Path, monkeypatch):
    monkeypatch.chdir(old_course)
    (old_course / "converted.md").write_text("# Seminar: survey design\n\nSee the [lab](<Week 1/lab1.docx>).\n",
                                             encoding="utf-8")
    plan = plan_file(old_course, """
units:
  - title: Sampling
    items:
      - {type: lesson, source: "Week 1/Lecture 01 - Sampling.pptx", title: Why we sample, objectives: [explain sampling],
         when: week 1 Mon}
      - {type: lesson, source: Week 1/lab1.docx, status: draft, objectives: [draw a sample]}
      - type: lesson                      # read through a connector and written out by the agent
        source: converted.md
        url: "https://drive.example.com/d/abc"
      - type: quiz                        # could not be read at all: a stub that says so
        title: Midterm
        url: "https://lms.example.edu/quiz/7"
        pending: "needs an export from the LMS"
        assessment: {due: [{at: week 8}], graded: true}
""")
    created = ok("add", "--from", plan, "--path", built)["created"]
    assert [item["id"] for item in created] == ["why-we-sample", "lab-1-drawing-samples", "seminar-survey-design",
                                                "midterm"]
    assert created[0]["from"].endswith("Sampling.pptx") and "from" not in created[3]
    report = ok("validate", "--path", built)
    assert (report["errors"], [w for w in report["warnings"] if "is required for type" not in w]) == ([], [])
    assert ok("outline", "--path", built)["outline"]["units"][-1] == {"title": "Sampling", "items": [
        {"file": "why-we-sample.md", "when": "week 1 Mon", "week": 1},
        {"file": "lab-1-drawing-samples.md"},
        {"file": "seminar-survey-design.md"},
        {"file": "midterm.md", "assessment": {"due": [{"at": "week 8", "week": 8}], "graded": True}},
    ]}

    meta, body, title = read(built / created[0]["path"])
    assert title == "Why we sample" and meta["objectives"] == ["explain sampling"] and "when" not in meta
    assert body.count("\n# ") + body.startswith("# ") == 1  # the plan's title, given once
    assert meta["original"] == "../raw/why-we-sample/Lecture 01 - Sampling.pptx"
    assert read(built / created[1]["path"])[0]["status"] == "draft"
    meta, body, _ = read(built / created[2]["path"])
    assert meta["url"] == "https://drive.example.com/d/abc" and "original" not in meta
    assert "[lab](lab-1-drawing-samples.md)" in body  # links between sources follow them into the course
    meta, body, _ = read(built / created[3]["path"])
    assert meta["pending"] == "needs an export from the LMS" and body.strip().startswith("# ")
    assert meta["assessment"] == {"due": [{"at": "week 8"}], "graded": True}

    plan.write_text("units:\n  - title: More\n    items:\n      - {type: lesson, source: nope.pptx}\n"
                    "      - {type: lesson, source: old.doc}\n", encoding="utf-8")
    message = error("add", "--from", plan, "--path", built)
    assert "source 'nope.pptx' is not a file" in message and "save it as .docx" in message


def test_convert_reads_a_file_as_markdown_without_adding_it(old_course: Path, tmp_path: Path):
    read = ok("convert", old_course / "Week 1" / "lab1.docx")
    assert read["title"] == "Lab 1: Drawing samples" and "1. Load the data" in read["markdown"]
    saved = ok("convert", old_course / "Week 1" / "Lecture 01 - Sampling.pptx", "--to", tmp_path / "deck.md")
    assert "markdown" not in saved and saved["pictures"] == 1
    assert "## Slide 1: Why we sample" in (tmp_path / "deck.md").read_text(encoding="utf-8")
    assert "save it as .docx" in error("convert", old_course / "old.doc")


def test_convert_can_render_a_deck_to_a_pdf_for_looking_at(old_course: Path, tmp_path: Path, office):
    from pypdf import PdfReader

    deck = old_course / "Week 1" / "Lecture 01 - Sampling.pptx"
    made = ok("convert", deck, "--pdf", tmp_path / "look" / "deck.pdf")
    assert made["pdf"] == str(tmp_path / "look" / "deck.pdf") and len(PdfReader(made["pdf"]).pages) == 3
    assert "only slide decks and Word files" in error("convert", old_course / "Week 1" / "hw1.pdf", "--pdf", tmp_path / "x.pdf")


def test_convert_says_what_is_missing_without_libreoffice(old_course: Path, tmp_path: Path):
    message = error("convert", old_course / "Week 1" / "lab1.docx", "--pdf", tmp_path / "lab.pdf")
    assert "LibreOffice is not installed" in message and not (tmp_path / "lab.pdf").exists()


def test_content_read_some_other_way_is_piped_in_with_where_it_came_from(built: Path):
    args = ["adopt", "-", "--type", "lesson", "--unit", "Basics", "--path", str(built)]
    said = ["--origin", "https://docs.example.com/d/xyz"]
    payload = ok(*args, *said, stdin="# Confidence intervals\n\nA range of plausible values.\n")
    assert payload["adopted"][0]["path"] == "text/confidence-intervals.md"
    assert "not stored" in payload["originals"]
    meta, body, _ = read(built / payload["adopted"][0]["path"])
    assert meta["url"] == "https://docs.example.com/d/xyz" and "imported" not in meta and "by" not in meta
    assert body.strip().endswith("A range of plausible values.")
    assert "- [Confidence intervals](text/confidence-intervals.md)" in contents(built).split("### Basics")[1]

    for extra, text, expected in (
        ([], "# T\n\nx\n", "needs --origin"),
        (said, "no heading here\n", "pass --title"),
        (said, "  \n", "no content arrived"),
    ):
        assert expected in error(*args, *extra, stdin=text)
    assert "http or https URL" in error(*args, "--origin", "the course pack", stdin="# T\n\nx\n")
    assert "one piece of markdown" in error("adopt", built / "course.yaml", "--type", "lesson", *said, "--path", built)
    # --title names such content, with a heading when it has none.
    titled = ok(*args, *said, "--title", "Margins of error", stdin="no heading here\n")["adopted"][0]
    assert read(built / titled["path"])[2] == "Margins of error"

    # The same from a file, for a shell with no way to pipe text in: non-Latin text arrives intact either way.
    written = built.parent / "written.md"
    written.write_text("# 置信区间\n\nUn intervalle de confiance à 95 %.\n", encoding="utf-8")
    payload = ok("adopt", written, "--type", "lesson", "--unit", "Basics", *said, "--path", built)
    meta, body, title = read(built / payload["adopted"][0]["path"])
    assert payload["adopted"][0]["id"] == "lesson-1"
    assert title == "置信区间" and meta["url"] == "https://docs.example.com/d/xyz"
    assert "à 95 %" in body and written.is_file()


# ---- figures from the library -----------------------------------------------------


def test_a_figure_is_copied_into_the_course_with_its_source_recorded(built: Path, tmp_path_factory):
    from test_refs import make_deck, picture

    work = tmp_path_factory.mktemp("figures")
    lib = work / "library"
    make_deck(work / "deck.pptx")

    def refs(*args) -> dict:
        result, payload = run("refs", "--library", lib, *args)
        assert payload["ok"] is True, payload
        return payload

    refs("add", work / "deck.pptx", "--kind", "course", "--author", "R. Fisher")
    key = refs("search", "telephone poll landline", "--figures")["results"][0]["figure"]
    used = refs("use", key, "--in", "intro", "--path", built)
    assert used["asset"] == "media/figures/sampling-methods/slide-02-1.png"
    assert (built / used["asset"]).read_bytes() == picture(seed=2)
    # A link that works from the file it will go in, and a credit to put under it.
    assert used["markdown"] == "![Slide 2: Bias in pictures](../media/figures/sampling-methods/slide-02-1.png)"
    assert used["credit"] == "Source: *Sampling methods*, R. Fisher, Slide 2: Bias in pictures."
    assert used["for"] == INTRO and used["credits_file"] == "text/credits.md"
    assert "sampling-methods" in used["next_step"]

    # Where it came from is kept in a text file a person can read, placed with the course's other documents.
    meta, credits, title = read(built / "text" / "credits.md")
    assert meta == {"type": "credits"} and title == "Credits"
    assert ("| [slide-02-1.png](../media/figures/sampling-methods/slide-02-1.png) | *Sampling methods*, R. Fisher "
            "| Slide 2: Bias in pictures |  | `sampling-methods` |") in credits
    assert contents(built).split("### Basics")[0].endswith("- [Credits](text/credits.md)\n\n")

    append(built / INTRO, f"\n{used['markdown']}\n\n{used['credit']}\n")
    set_meta(built / INTRO, objectives=["Read a Venn diagram"])
    report = ok("validate", "--path", built)
    assert (report["errors"], report["warnings"]) == ([], [])

    # Using it again adds no second row, and without --in the link is from the course root.
    again = refs("use", key, "--path", built)
    assert again["already_listed"] is True and again["markdown"].endswith("(media/figures/sampling-methods/slide-02-1.png)")
    assert "--in" in again["note"]
    assert (built / "text" / "credits.md").read_text(encoding="utf-8").count("slide-02-1.png") == 2  # one row: label, link
    assert contents(built).count("text/credits.md") == 1
    result, payload = run("refs", "--library", lib, "use", "0000000000", "--path", built)
    assert result.exit_code == 1 and "no figure with id" in payload["error"]


# ---- hook -------------------------------------------------------------------------


def fire(path: Path):
    event = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(path)}})
    return run("hook", "post-edit", stdin=event)


def test_hook_refreshes_the_homepage_and_blocks_only_on_course_errors(built: Path, tmp_path_factory):
    # A valid file written by hand: the hook does not block, the homepage lists it, and it is told to place it.
    new = built / "text" / "extra.md"
    new.write_text(frontmatter.join({"type": "lesson"}, "# Extra"), encoding="utf-8")
    result, payload = fire(new)
    assert result.exit_code == 0 and result.stderr == ""
    assert "Not placed" in payload["hookSpecificOutput"]["additionalContext"]
    assert contents(built).endswith("### Not placed\n\n- [Extra](text/extra.md)\n")

    # An invalid one: the errors go back to the agent.
    set_meta(new, type="seminar")
    result, _ = fire(new)
    assert result.exit_code == 2
    assert "type 'seminar' is not a type declared" in result.stderr

    # An edit is not blamed for another file's problems: a clean file passes while the course is broken,
    # and a broken file hears about itself, with the rest only counted.
    assert fire(built / INTRO)[0].exit_code == 0
    set_meta(built / NEXT, references="intro-stats")
    result, _ = fire(built / NEXT)
    assert result.exit_code == 2
    assert "references must be a list" in result.stderr and "seminar" not in result.stderr
    assert "1 other problem(s) elsewhere" in result.stderr

    # A file in a folder of text/ is watched like any other.
    (built / "text" / "lab-1").mkdir()
    stray = built / "text" / "lab-1" / "first.md"
    stray.write_text("# First\n", encoding="utf-8")
    result, _ = fire(stray)
    assert result.exit_code == 2 and "text/lab-1/first.md: no metadata block" in result.stderr
    assert "- [First](text/lab-1/first.md)" in contents(built)

    # course.yaml can invalidate any file, so an edit to it hears about all of them.
    result, _ = fire(built / "course.yaml")
    assert result.exit_code == 2 and "3 problem(s) remain" in result.stderr and "seminar" in result.stderr
    manifest = built / "course.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("  quiz:\n", "  quiz:\n    template: templates/quiz.md\n"),
                        encoding="utf-8")
    result, _ = fire(manifest)
    # Settings that do not read stop the check there: they are the one problem to fix first.
    assert result.exit_code == 2 and "types.quiz.template" in result.stderr and "seminar" not in result.stderr
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("    template: templates/quiz.md\n", ""),
                        encoding="utf-8")

    # Gaps in the edited file are passed back as context and do not block: half-drafted work is normal.
    set_meta(built / NEXT, references=[])
    append(built / NEXT, "\nWhat comes next.\n")
    result, payload = fire(built / NEXT)
    assert result.exit_code == 0 and result.stderr == ""
    assert payload["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "'objectives' is required" in payload["hookSpecificOutput"]["additionalContext"]

    # Files that are not course text never trigger it, even while the course is broken.
    (built / "media" / "notes.md").write_text("# Notes\n", encoding="utf-8")
    assert fire(built / "media" / "notes.md")[0].exit_code == 0
    assert fire(built / "templates" / "lesson.md")[0].exit_code == 0
    assert fire(tmp_path_factory.mktemp("elsewhere") / "file.md")[0].exit_code == 0
    assert run("hook", "post-edit", stdin="not json")[0].exit_code == 0


def test_hook_keeps_the_outline_label_in_step_with_a_retitled_file(built: Path):
    intro = built / INTRO
    intro.write_text(intro.read_text(encoding="utf-8").replace("# Intro\n", "# Getting started\n"), encoding="utf-8")
    result, payload = fire(intro)
    assert result.exit_code == 0 and payload is None
    assert "- [Getting started](text/intro.md)" in contents(built) and "[Intro]" not in contents(built)
    # A file deleted by hand leaves the outline at the next edit.
    (built / NEXT).unlink()
    assert fire(intro)[0].exit_code == 0
    assert "next-steps" not in contents(built)
    assert ok("validate", "--strict", "--path", built)["warnings"] == []


# ---- errors -----------------------------------------------------------------------


def test_every_area_reports_its_problems_the_same_way(built: Path, monkeypatch):
    # A problem from any area, raised in any command, comes back as the same JSON error.
    from course_copilot import cli
    from course_copilot.kits import KitError
    from course_copilot.refs import RefsError

    for raised in (KitError("a kit problem"), RefsError("a library problem")):
        def boom(*args, raised=raised, **kwargs):
            raise raised

        monkeypatch.setattr(cli, "organize", boom)
        assert error("organize", "-", "--path", built, stdin="units: []\n") == str(raised)


def test_a_bug_is_still_reported_as_json(built: Path, monkeypatch):
    from course_copilot import cli

    def boom(*args, **kwargs):
        raise KeyError("oops")

    monkeypatch.setattr(cli, "organize", boom)
    result, payload = run("organize", "-", "--path", built, stdin="units: []\n")
    assert result.exit_code == 1
    assert payload["ok"] is False and payload["bug"] is True and payload["error"] == "unexpected KeyError: 'oops'"
    assert "Traceback" in result.stderr


def test_outline_lists_files_in_no_unit_in_the_order_the_homepage_does(built: Path):
    ok("add", "lesson", "Zeta", "--path", built)
    ok("add", "lesson", "Alpha", "--path", built)
    shown = ok("outline", "--path", built)
    assert shown["unplaced"] == ["zeta.md", "alpha.md"]  # as listed under "Not placed", not by path
    assert [entry["id"] for entry in shown["files"]][-2:] == ["zeta", "alpha"]


# ---- status, and the hooks at the start of a session and the end of a turn ---------------------------


def test_status_counts_files_and_finds_the_sections_still_empty(built: Path):
    payload = ok("status", "--path", built)
    assert payload["errors"] == 0 and payload["files"] >= 2 and payload["types"]
    assert "Description" in payload["context.md"]["empty_sections"]
    assert "Lectures" in payload["style.md"]["empty_sections"]
    # "Teaching style" points at style.md, so it is not empty.
    assert "Teaching style" not in payload["context.md"]["empty_sections"]


def stop(root: Path, session: str, **extra):
    return run("hook", "stop", stdin=json.dumps({"session_id": session, "cwd": str(root), **extra}))


def touch_after_mark(path: Path, session: str) -> None:
    # File times can be coarse, so a file changed "this turn" is dated clearly after the mark.
    from course_copilot.status import _stamp
    later = _stamp(session).stat().st_mtime + 10
    os.utime(path, (later, later))


def test_session_start_says_where_the_course_stands_and_nothing_elsewhere(built: Path, tmp_path_factory):
    event = {"session_id": "start-1", "cwd": str(built / "text")}
    result, payload = run("hook", "session-start", stdin=json.dumps(event))
    context = payload["hookSpecificOutput"]["additionalContext"]
    assert payload["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "This folder is a course repo" in context and "error(s)" in context
    assert "context.md has" in context and "empty section(s)" in context

    elsewhere = {"session_id": "start-2", "cwd": str(tmp_path_factory.mktemp("not-a-course"))}
    result = CliRunner().invoke(main, ["hook", "session-start"], input=json.dumps(elsewhere))
    assert result.exit_code == 0 and result.output == ""
    assert run("hook", "session-start", stdin="not json")[0].exit_code == 0


def test_stop_checks_only_what_the_turn_changed_however_it_was_changed(built: Path):
    session = "stop-1"
    # No mark yet, as when the plugin is enabled mid-session: nothing is checked, and the mark is set.
    assert stop(built, session)[0].exit_code == 0

    # A problem from before the turn is not this turn's to fix.
    set_meta(built / INTRO, references="intro-stats")
    run("hook", "session-start", stdin=json.dumps({"session_id": session, "cwd": str(built)}))
    assert stop(built, session)[0].exit_code == 0

    # A file broken this turn by any means, here a plain write, goes back to the agent, with only its problems.
    set_meta(built / NEXT, type="seminar")
    touch_after_mark(built / NEXT, session)
    result = stop(built, session)
    assert result[0].exit_code == 2
    assert "type 'seminar' is not a type declared" in result[0].stderr and "references must be a list" not in result[0].stderr

    # Asked once, never in a loop: the next stop lets the agent finish.
    touch_after_mark(built / NEXT, session)
    assert stop(built, session, stop_hook_active=True)[0].exit_code == 0

    # A file added outside the editing tools is put on the homepage.
    new = built / "text" / "added-by-script.md"
    new.write_text(frontmatter.join({"type": "lesson"}, "# Added by script"), encoding="utf-8")
    touch_after_mark(new, session)
    set_meta(built / NEXT, type="lesson")
    set_meta(built / INTRO, references=[])
    touch_after_mark(built / NEXT, session)
    assert stop(built, session)[0].exit_code == 0
    assert "[Added by script](text/added-by-script.md)" in contents(built)


def test_a_link_into_the_library_is_not_taken_for_a_missing_file(built: Path):
    page = built / INTRO
    page.write_text(page.read_text(encoding="utf-8") + "\nSee [Lohr, ch. 2](ref:lohr-sampling-3e).\n", encoding="utf-8")
    payload = ok("validate", "--path", built)
    assert not any("lohr-sampling-3e" in str(problem) for problem in payload["warnings"] + payload["errors"])


# ---- drafts -----------------------------------------------------------------------


def test_a_draft_is_worked_on_outside_the_course_and_accepted_into_it(built: Path):
    # A draft starts as a copy of the course's file, and nothing in the course lists it.
    started = ok("draft", "start", "intro", "--path", built)
    assert started == {"ok": True, "draft": "text/intro.draft.md", "of": INTRO}
    assert "already exists" in error("draft", "start", "intro", "--path", built)
    draft = built / "text" / "intro.draft.md"
    append(draft, "\nThe mean is the balance point, as in [next](next-steps.md).\n")
    report = ok("validate", "--strict", "--path", built)  # half-written: its blank objectives wait
    assert report["drafts"] == ["text/intro.draft.md"] and report["items"] == 3 and report["warnings"] == []
    assert "intro.draft.md" not in contents(built)
    assert ok("outline", "--path", built)["drafts"] == ["intro.draft.md"]
    assert ok("status", "--path", built)["drafts"] == ["intro.draft.md"]
    assert ok("draft", "list", "--path", built)["drafts"] == [
        {"draft": "text/intro.draft.md", "of": INTRO, "new": False}]

    # The course may not link to a draft or list it in the outline.
    append(built / NEXT, "\nSee [the draft](intro.draft.md).\n")
    assert f"{NEXT}: links to the draft text/intro.draft.md" in " ".join(gaps(built))
    (built / NEXT).write_text((built / NEXT).read_text(encoding="utf-8").replace("\nSee [the draft](intro.draft.md).\n", ""),
                              encoding="utf-8")

    # Its difference is shown before it is accepted; accepting puts its text in place and removes it.
    shown = ok("draft", "diff", "intro", "--path", built)
    assert shown["new"] is False and shown["added"] == 2 and shown["removed"] == 0
    assert "+The mean is the balance point" in shown["diff"]
    set_meta(draft, type="seminar")
    assert "has problems to fix" in error("draft", "accept", "intro", "--path", built)
    set_meta(draft, type="lesson")
    accepted = ok("draft", "accept", "intro", "--path", built)
    assert accepted["replaced"] is True and not draft.exists()
    assert "balance point" in (built / INTRO).read_text(encoding="utf-8")
    # Now in the course, its blanks are the course's to fill.
    assert gaps(built, about="required") == [f"{INTRO}: 'objectives' is required for type 'lesson'"]


def test_a_draft_of_a_new_file_takes_its_id_and_is_placed_when_accepted(built: Path):
    draft = built / "text" / "spread.draft.md"
    draft.write_text(frontmatter.join({"type": "lesson", "objectives": ["measure spread"]}, "# Spread\n\nVariance."),
                     encoding="utf-8")
    # Its id is spoken for: a new file of that title is named otherwise.
    assert ok("add", "lesson", "Spread", "--unit", "Basics", "--path", built)["id"] == "basics-spread"
    assert ok("draft", "list", "--path", built)["drafts"][0]["new"] is True
    assert ok("draft", "diff", "spread", "--path", built)["new"] is True
    accepted = ok("draft", "accept", "spread", "--after", "intro", "--path", built)
    assert accepted["replaced"] is False and accepted["placed"] == "after intro.md"
    assert (built / "text" / "spread.md").is_file() and not draft.exists()
    assert ok("outline", "--path", built)["outline"]["units"][1]["items"][1] == {"file": "spread.md"}
    assert "no draft" in error("draft", "accept", "spread", "--path", built)
