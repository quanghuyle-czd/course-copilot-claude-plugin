"""Create a new course repo from a preset.

A preset is only a starting point: a course.yaml naming its types (what each holds is in the
conventions) and a few course-wide documents in text/. Everything it writes can be edited afterwards.
"""

import json
import shutil
import subprocess
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

from course_copilot import homepage
from course_copilot.errors import CourseCopilotError
from course_copilot.kits import KitError, apply_kits, check_course, find_kit, term_source
from course_copilot.workspace import MANIFEST, MEDIA_DIR, RAW_DIR, TEXT_DIR, load_course

DEFAULT_PRESET = "semester"
# Claude Code's shared settings for the folder: they name the plugin and where it comes from, so whoever opens a
# copy of the course is offered it.
CLAUDE_SETTINGS = ".claude/settings.json"
# Files every course gets, whatever the preset: bundled name -> name in the course repo.
SHARED_FILES = {"AGENTS.md": "AGENTS.md", "gitignore": ".gitignore", "context.md": "context.md", "style.md": "style.md",
                "claude-settings.json": CLAUDE_SETTINGS}
EMPTY_DIRS = (TEXT_DIR, RAW_DIR, MEDIA_DIR)
# Files that must carry the course's rules even when the folder already had its own.
MERGE_FILES = ("AGENTS.md",)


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


def _git_init(target: Path) -> str:
    """Make the course a git repo, unless it is already inside one. Nothing is committed."""
    if shutil.which("git") is None:
        return "git is not installed, so the course is not under version control"
    inside = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=target, capture_output=True, text=True)
    if inside.returncode == 0 and inside.stdout.strip() == "true":
        return "already inside a git repository"
    made = subprocess.run(["git", "init", "--quiet"], cwd=target, capture_output=True, text=True)
    return "initialised; nothing is committed yet" if made.returncode == 0 else f"git init failed: {made.stderr.strip()}"


def init_course(target: Path, title: str, preset: str = DEFAULT_PRESET, git: bool = True,
                kits: list[str] = (), term: str | None = None) -> dict:
    """Write a preset into `target`, then any kits over it, in order. Existing files are left alone."""
    if (target / MANIFEST).exists():
        raise CourseExists(f"{target / MANIFEST} already exists")
    if term is not None and not kits:
        raise KitError("--term takes a term's calendar from a kit, so it needs --kit")
    found = [find_kit(name) for name in kits]  # fail before writing anything
    if term is not None:
        term_source(found, term)
    target.mkdir(parents=True, exist_ok=True)

    sources = [(dest, _templates() / "course" / name) for name, dest in SHARED_FILES.items()]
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
        if rel == CLAUDE_SETTINGS and dest.exists():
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

    applied = None
    if kits:
        # Each kit is laid over the preset: it replaces what this command just wrote, never what was already there.
        applied = apply_kits(target, list(kits), title, term, overwritable=set(created))
        check_course(target, applied["written"])
        created = sorted(set(created) | {rel for rel in applied["written"] if rel not in skipped})

    for name in EMPTY_DIRS:
        (target / name).mkdir(exist_ok=True)
    had_homepage = (target / homepage.HOME_FILE).is_file()
    before = (target / homepage.HOME_FILE).read_text(encoding="utf-8") if had_homepage else None
    from course_copilot.content import place_course_wide

    course = load_course(target)
    # The preset's and kits' documents are the course-wide unit the outline starts with.
    place_course_wide(target, course, [rel for rel in created if rel.startswith(f"{TEXT_DIR}/")])
    if before is None or (target / homepage.HOME_FILE).read_text(encoding="utf-8") != before:
        # An index.md that was already there keeps its text and gains the generated lists.
        (updated if had_homepage else created).append(homepage.HOME_FILE)

    result = {"root": str(target.resolve()), "preset": preset, "created": sorted(created), "skipped": skipped,
              "updated": updated}
    if applied:
        result["kits"] = applied["kits"]
        result.update({key: applied[key] for key in ("kept", "calendar", "calendar_problem") if key in applied})
        if "next_step" in applied:
            result["calendar_next_step"] = applied["next_step"]
    if git:
        result["git"] = _git_init(target)
    if to_merge:
        # Agents read these files for the course's rules, so an existing one must gain them by hand.
        result["to_merge"] = to_merge
        result["next_step"] = (
            f"{', '.join(to_merge)} already existed and was left unchanged, so it does not yet describe this "
            f"course. Add the text given under `to_merge` to it, keeping what is already there."
        )
    return result
