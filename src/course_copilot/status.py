"""Where a course stands, in a few numbers: what `course status` prints and what an agent is told when a session opens.

Also the hooks' record of when an agent last finished a turn, so the end-of-turn check looks only at what the
turn changed.
"""

import re
import tempfile
from collections import Counter
from pathlib import Path

import yaml
from pydantic import ValidationError

from course_copilot import frontmatter
from course_copilot.workspace import (
    CONTEXT_FILE, HOME_FILE, MANIFEST, STYLE_FILE, TEXT_DIR, is_placeholder, is_stub, load_course, scan, validate,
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
    """The course's title, its files by type, its stubs, placeholders and drafts, its problems counted, and which of
    its top files are unfilled."""
    report = validate(root)
    found: dict = {"root": root.as_posix(), "title": None,
                   "errors": len(report.errors), "warnings": len(report.warnings)}
    try:
        course = load_course(root)
    except (yaml.YAMLError, ValidationError, OSError):
        return found
    nodes, scanned = scan(root, course)
    found["title"] = course.title
    found["files"] = len(nodes)
    found["types"] = dict(Counter(node.type or "(none)" for node in nodes).most_common())
    found["stubs"] = sum(is_stub(node.meta) for node in nodes)
    found["placeholders"] = sum(not is_stub(node.meta) and _empty(root / node.path) for node in nodes)
    found["drafts"] = [draft.removeprefix(f"{TEXT_DIR}/") for draft in scanned.drafts]
    for name in (CONTEXT_FILE, STYLE_FILE):
        empty = empty_sections(root / name)
        found[name] = "missing" if empty is None else {"empty_sections": empty}
    return found


def describe(found: dict) -> str:
    """`status` as a few lines for an agent opening a session in the course."""
    lines = [f"This folder is a course repo: \"{found['title'] or '(course.yaml does not read)'}\" at {found['root']}. "
             "The course-copilot skills apply here; run `course outline` for its outline."]
    if "files" in found:
        types = ", ".join(f"{count} {name}" for name, count in found["types"].items()) or "none yet"
        waiting = [f"{found[key]} {key}" for key in ("stubs", "placeholders") if found[key]]
        lines.append(f"Files in {TEXT_DIR}/: {found['files']} ({types})" + (f"; not written yet: {', '.join(waiting)}."
                                                                             if waiting else "."))
        if found["drafts"]:
            lines.append(f"Drafts in progress, not part of the course until accepted: {', '.join(found['drafts'])}.")
    lines.append(f"`course validate`: {found['errors']} error(s), {found['warnings']} warning(s).")
    for name in (CONTEXT_FILE, STYLE_FILE):
        state = found.get(name)
        if state == "missing":
            lines.append(f"{name} is missing.")
        elif state and state["empty_sections"]:
            lines.append(f"{name} has {len(state['empty_sections'])} empty section(s): "
                         f"{', '.join(state['empty_sections'])}. Fill them from the course's material "
                         f"(see the course-onboarding skill) before drafting; never by guessing.")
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
