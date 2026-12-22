"""Where a course stands, in a few numbers: what `course status` prints and what an agent is told when a session opens.

Also the hooks' record of when an agent last finished a turn, so the end-of-turn check looks only at what the
turn changed.
"""

import json
import re
import tempfile
from collections import Counter
from pathlib import Path

import yaml
from pydantic import ValidationError

from course_copilot import frontmatter, materials
from course_copilot.content import ContentError
from course_copilot.workspace import (
    CONTEXT_FILE, HOME_FILE, MANIFEST, STYLE_FILE, TEXT_DIR, files_home, is_placeholder, is_stub, load_course, scan,
    validate,
)

COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
SECTION = re.compile(r"^## +(.+?)\s*$", re.MULTILINE)


def empty_sections(path: Path) -> list[str] | None:
    """The `## ` sections of a file with nothing in them but comments; None if the file is missing."""
    if not path.is_file():
        return None
    _, body = frontmatter.split(path.read_text(encoding="utf-8"))
    headings = list(SECTION.finditer(body))
    empty = []
    for at, heading in enumerate(headings):
        end = headings[at + 1].start() if at + 1 < len(headings) else len(body)
        if not COMMENT.sub("", body[heading.end():end]).strip():
            empty.append(heading.group(1))
    return empty


def _empty(path: Path) -> bool:
    try:
        return is_placeholder(frontmatter.split(path.read_text(encoding="utf-8"))[1])
    except (OSError, ValueError):
        return False


def status(root: Path) -> dict:
    """The course's title, its files by type, its stubs and placeholders, its problems counted, and which of
    its top files are unfilled."""
    report = validate(root)
    found: dict = {"root": root.as_posix(), "files_in": files_home(root).as_posix(), "title": None,
                   "errors": len(report.errors), "warnings": len(report.warnings)}
    try:
        course = load_course(root)
    except (yaml.YAMLError, ValidationError, OSError):
        return found
    nodes, _ = scan(root, course)
    found["title"] = course.title
    found["files"] = len(nodes)
    found["types"] = dict(Counter(node.type or "(none)" for node in nodes).most_common())
    found["stubs"] = sum(is_stub(node.meta) for node in nodes)
    found["placeholders"] = sum(not is_stub(node.meta) and _empty(root / node.path) for node in nodes)
    try:
        found["materials"] = {key: entries for key, entries in materials.survey(root, course).items() if entries}
        if files_home(root) != root and not course.materials and any(
                (original := materials.original_of(root, node)) and not (files_home(root) / original).is_relative_to(root)
                for node in nodes):
            found["materials"]["no_folders_listed"] = True
    except (ContentError, OSError, ValueError) as exc:
        found["materials"] = {"error": str(exc)}
    for name in (CONTEXT_FILE, STYLE_FILE):
        try:
            empty = empty_sections(root / name)
        except (OSError, ValueError) as exc:
            found[name] = {"error": str(exc).splitlines()[0]}
            continue
        found[name] = "missing" if empty is None else {"empty_sections": empty}
    return found


def _named(names: list[str]) -> str:
    names = list(dict.fromkeys(names))
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def _materials(found: dict, synced: dict) -> list[str]:
    """The lines about the instructor's files: what the index caught up with, and what needs someone."""
    if "error" in found:
        return [found["error"]]
    said = []
    if synced.get("refreshed"):
        said.append(f"Changed since last time, and the index is up to date with them: {_named(synced['refreshed'])}.")
    if synced.get("relinked"):
        said.append(f"The files of these moved, and the index follows them: {_named(synced['relinked'])}.")
    if synced.get("waiting"):
        said.append(f"Changed but not indexed again yet: {_named(synced['waiting'])}. Run `course materials refresh`.")
    for failure in synced.get("failed", [])[:5]:
        said.append(f"Changed but could not be read, so the index has the old text of it: {failure['material']} ({failure['why']})")
    if synced.get("left"):
        said.append(f"Changed, but the index's text of them was edited too, so it was left: {_named(synced['left'])}. Ask the "
                    f"user which to keep (`course materials refresh --help`).")
    if not synced and found.get("changed"):
        said.append(f"Changed since they were indexed: {_named([change['material'] for change in found['changed']])}. "
                    f"`course materials refresh` updates the index.")
    if found.get("new"):
        said.append(f"New files, not in the index: {_named(found['new'])}. Ask whether they belong to the course: `course adopt` "
                    f"indexes one, `course materials done` sets it aside.")
    if found.get("missing"):
        said.append(f"Gone, though the index has text of them: {_named([entry['material'] for entry in found['missing']])}. Ask "
                    f"whether that was meant. If a new file is one of them renamed and changed, `course adopt <file> --for "
                    f"<id>` ties it to its entry.")
    if found.get("not_recorded"):
        said.append(f"Nothing was noted of how these were when they were indexed, so the index may be behind them: "
                    f"{_named(found['not_recorded'])}. Compare them with their text, then `course materials refresh <file> "
                    f"--replace-edits` or `course materials done <file>`.")
    if found.get("unreadable"):
        said.append(f"There, but could not be opened, so the index may be behind them: {_named(found['unreadable'])}.")
    if found.get("not_here"):
        said.append(f"The files behind {len(found['not_here'])} text file(s) are not here, as in a copy of the index shared "
                    f"without them. The text can be read; the files cannot be opened or changed.")
    if found.get("no_folders_listed"):
        said.append("No folders are listed under `materials` in course.yaml, so new files the user adds go unnoticed: ask which "
                    "folders belong to the course, and list them.")
    return said


def unfinished(synced: dict) -> list[str]:
    """What an agent should hear at the end of a turn: files it changed that the index could not follow."""
    return _materials({}, {key: synced[key] for key in ("left", "failed") if synced.get(key)})


def describe(found: dict, synced: dict | None = None) -> str:
    """`status` as a few lines for an agent opening a session in the course."""
    lines = [f"There is a course here: \"{found['title'] or '(course.yaml does not read)'}\", in {found['root']}. "
             "The course-copilot skills apply; run `course outline` for its outline."]
    if found["files_in"] != found["root"]:
        lines.append(f"The course itself is the user's files in {found['files_in']}: read and change those, new work goes there "
                     f"too, and read only what they say belongs to the course. {found['root']} is the index of them and what "
                     f"to know about the course. Read AGENTS.md, context.md and style.md there before working on it. The paths "
                     f"`course` and the skills give, such as text/, are in that folder.")
    if "files" in found:
        types = ", ".join(f"{count} {name}" for name, count in found["types"].items()) or "none yet"
        waiting = [f"{found[key]} {key}" for key in ("stubs", "placeholders") if found[key]]
        lines.append(f"Files in {TEXT_DIR}/: {found['files']} ({types})" + (f"; not written yet: {', '.join(waiting)}."
                                                                             if waiting else "."))
    lines += _materials(found.get("materials", {}), synced or {})
    lines.append(f"`course validate`: {found['errors']} error(s), {found['warnings']} warning(s).")
    for name in (CONTEXT_FILE, STYLE_FILE):
        state = found.get(name)
        if state == "missing":
            lines.append(f"{name} is missing.")
        elif state and "error" in state:
            lines.append(f"{name} cannot be read: {state['error']}. Fix it before relying on it.")
        elif state and state["empty_sections"]:
            lines.append(f"{name} has {len(state['empty_sections'])} empty section(s): "
                         f"{', '.join(state['empty_sections'])}. Fill them from the course's material "
                         f"(see the start-course skill) before writing; never by guessing.")
    return "\n".join(lines)


# ---- what a turn changed ----------------------------------------------------------------


def _stamp(session: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session) or "session"
    return Path(tempfile.gettempdir()) / "course-copilot-hooks" / f"{safe}.stamp"


def mark(session: str) -> None:
    """Note that the agent is at a fresh start: what is changed from now on is this turn's."""
    stamp = _stamp(session)
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text("", encoding="utf-8", newline="\n")


def seen(session: str) -> dict | None:
    """How the instructor's files stood when the index last caught up with them in this session (`materials.standing`)."""
    try:
        found = json.loads(_stamp(session).with_suffix(".seen").read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else None
    except (OSError, ValueError):
        return None


def note_seen(session: str, standing: dict) -> None:
    path = _stamp(session).with_suffix(".seen")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(standing), encoding="utf-8", newline="\n")


def changed_since_mark(root: Path, session: str) -> list[str] | None:
    """The course files changed since the last mark, relative to the root; None if there is no mark."""
    stamp = _stamp(session)
    if not stamp.is_file():
        return None
    since = stamp.stat().st_mtime
    candidates = [root / name for name in (MANIFEST, HOME_FILE, CONTEXT_FILE, STYLE_FILE)]
    folder = root / TEXT_DIR
    if folder.is_dir():
        candidates += sorted(folder.rglob("*.md"))
    return [path.relative_to(root).as_posix() for path in candidates
            if path.is_file() and path.stat().st_mtime > since]
