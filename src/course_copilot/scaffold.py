"""Create a new course repo from a preset.

A preset is only a starting point: a course.yaml naming its types (what each holds is in the
conventions). Everything it writes can be edited afterwards.
"""

import json
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

from course_copilot import homepage
from course_copilot.errors import CourseCopilotError
from course_copilot.workspace import COURSE_DIR, MANIFEST, MEDIA_DIR, TEXT_DIR, find_root, load_course

DEFAULT_PRESET = "semester"
# Claude Code's shared settings: they name the plugin and where it comes from, so whoever opens the course is offered it.
# Claude Code reads them only from the folder it is opened in. That is the instructor's folder, around the course's own,
# or the course's own where only that was shared, so both have them.
CLAUDE_SETTINGS = ".claude/settings.json"
FOLDER_SETTINGS = f"../{CLAUDE_SETTINGS}"
FOLDER_AGENTS = "../AGENTS.md"  # for assistants without the plugin, which would not know what the course's folder is
# Files every course gets, whatever the preset: bundled name -> name in the course repo.
SHARED_FILES = {"AGENTS.md": "AGENTS.md", "context.md": "context.md", "style.md": "style.md",
                "claude-settings.json": CLAUDE_SETTINGS}
EMPTY_DIRS = (TEXT_DIR, MEDIA_DIR)
# Files that must carry the course's rules even when the folder already had its own.
MERGE_FILES = ("AGENTS.md", FOLDER_AGENTS)


class CourseExists(CourseCopilotError):
    """The folder is already a course."""


def _templates() -> Traversable:
    return resources.files("course_copilot") / "templates"


def presets() -> list[str]:
    return sorted(entry.name for entry in (_templates() / "presets").iterdir() if entry.is_dir())


def _files(folder: Traversable, prefix: str = "") -> list[tuple[str, Traversable]]:
    found = []
    for entry in sorted(folder.iterdir(), key=lambda item: item.name):
        if entry.is_dir():
            found += _files(entry, f"{prefix}{entry.name}/")
        else:
            found.append((f"{prefix}{entry.name}", entry))
    return found


def _add_settings(dest: Path, text: str) -> bool | None:
    """Add the plugin's entries to Claude Code settings the folder already has, keeping the rest.

    Whether anything was added; None when the file cannot be read as JSON objects, so it is left alone.
    """
    try:
        settings = json.loads(dest.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(settings, dict):
        return None
    changed = False
    for key, entries in json.loads(text).items():
        if not isinstance(settings.setdefault(key, {}), dict):
            return None
        for name, value in entries.items():
            if name not in settings[key]:
                settings[key][name] = value
                changed = True
    if changed:
        dest.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return changed


def init_course(target: Path, title: str, preset: str = DEFAULT_PRESET) -> dict:
    """Write a preset into `course-copilot/` inside `target`, the folder with the instructor's own files, if any.

    Beside it go only a short `AGENTS.md` that points to it, unless there is one, and a hidden `.claude/settings.json`, or
    two entries in the one already there. Nothing else in
    `target` is touched, and existing files are left alone.
    """
    if target.resolve() == Path.home().resolve():
        raise CourseCopilotError("this is your home folder, not a course's; make a folder for the course and start it there")
    around = find_root(target)
    if around and (around in (target.resolve(), target.resolve() / COURSE_DIR) or target.resolve().is_relative_to(around)):
        raise CourseExists(f"{around / MANIFEST} already exists")
    beside = target.is_dir() and any(not entry.name.startswith(".") and entry.name != COURSE_DIR for entry in target.iterdir())
    target = target / COURSE_DIR
    target.mkdir(parents=True, exist_ok=True)

    sources = [(dest, _templates() / "course" / name) for name, dest in SHARED_FILES.items()]
    sources += [(FOLDER_SETTINGS, _templates() / "course" / "claude-settings.json"),
                (FOLDER_AGENTS, _templates() / "course" / "folder-AGENTS.md")]
    sources += _files(_templates() / "presets" / preset)
    created: list[str] = []
    skipped: list[str] = []
    to_merge: dict[str, str] = {}
    updated: list[str] = []
    for rel, source in sources:
        dest = target / rel
        text = source.read_text(encoding="utf-8")
        # A JSON string is a valid YAML scalar, so quotes and colons in titles are safe.
        text = text.replace("{{course_title_yaml}}", json.dumps(title, ensure_ascii=False))
        text = text.replace("{{course_title}}", title)
        if rel in (CLAUDE_SETTINGS, FOLDER_SETTINGS) and dest.exists():
            added = _add_settings(dest, text)
            if added is None:
                skipped.append(rel)
                to_merge[rel] = text
            elif added:
                updated.append(rel)
            continue
        if dest.exists():
            skipped.append(rel)
            if rel in MERGE_FILES:
                to_merge[rel] = text
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8", newline="\n")
        created.append(rel)

    for name in EMPTY_DIRS:
        (target / name).mkdir(exist_ok=True)
    had_homepage = (target / homepage.HOME_FILE).is_file()
    before = (target / homepage.HOME_FILE).read_text(encoding="utf-8") if had_homepage else None
    homepage.write(target, load_course(target))
    if before is None or (target / homepage.HOME_FILE).read_text(encoding="utf-8") != before:
        # An index.md that was already there keeps its text and gains the generated lists.
        (updated if had_homepage else created).append(homepage.HOME_FILE)

    result = {"root": str(target.resolve()), "preset": preset, "created": sorted(created), "skipped": skipped,
              "updated": updated}
    if beside:
        result["materials"] = ("the folder already holds files, which stay as they are: agree with the user which of its folders "
                               "belong to the course, and list those under `materials` in course.yaml")
    if to_merge:
        # Agents read these files for the course's rules, so an existing one must gain them by hand.
        result["to_merge"] = to_merge
        result["next_step"] = (
            f"{', '.join(to_merge)} already existed and was left unchanged, so it does not yet describe this "
            f"course. Add the text given under `to_merge` to it, keeping what is already there."
        )
    return result
