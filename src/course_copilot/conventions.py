"""The conventions every course follows (conventions.md, shipped with the tool), and a course's own exceptions.

The tool enforces none of it: it is the shared vocabulary agents write by. A course that does something
differently says so in its style.md, under "## Kinds of file", which wins over the conventions for that kind.
"""

import re
from importlib import resources
from pathlib import Path

from course_copilot.errors import CourseCopilotError
from course_copilot.markdown import without_fenced
from course_copilot.workspace import STYLE_FILE

KINDS = "Kinds of file"


class ConventionsError(CourseCopilotError):
    """A part of the conventions that does not exist."""


def text() -> str:
    return (resources.files("course_copilot") / "conventions.md").read_text(encoding="utf-8")


def _headings(markdown: str, level: int) -> list[tuple[str, int, int]]:
    """(title, start, end) of each heading of `level` hashes, its end being the next heading of that level or higher."""
    marks = list(re.finditer(rf"^(#{{1,{level}}}) (.+?)\s*$", markdown, re.MULTILINE))
    found = []
    for index, mark in enumerate(marks):
        if len(mark.group(1)) != level:
            continue
        end = next((later.start() for later in marks[index + 1:] if len(later.group(1)) <= level), len(markdown))
        found.append((mark.group(2).strip(), mark.start(), end))
    return found


def _outside_fences(markdown: str) -> str:
    """The text with fenced blocks blanked out (same length), so headings inside examples are not taken for real ones."""
    return without_fenced(markdown, keep_length=True)


def section(heading: str, markdown: str | None = None) -> str:
    """One `## ` or `### ` section of the conventions (or of `markdown`), by its heading, ignoring case."""
    markdown = text() if markdown is None else markdown
    plain = _outside_fences(markdown)
    for level in (2, 3):
        for title, start, end in _headings(plain, level):
            if title.casefold() == heading.strip().casefold():
                return markdown[start:end].rstrip() + "\n"
    names = [title for title, _, _ in _headings(plain, 2)]
    raise ConventionsError(f"no section '{heading}' in the conventions; its sections are: {', '.join(names)}")


def _kind(markdown: str, type_name: str) -> str | None:
    """The `### <kind>` entry for a type under "## Kinds of file" in `markdown`, if it has one."""
    plain = _outside_fences(markdown)
    kinds = next(((start, end) for title, start, end in _headings(plain, 2) if title.casefold() == KINDS.casefold()), None)
    if kinds is None:
        return None
    wanted = type_name.replace("-", " ").casefold()
    for title, start, end in _headings(plain[:kinds[1]], 3):
        if start > kinds[0] and title.replace("-", " ").casefold() == wanted:
            return markdown[start:end]
    return None


def sections_for(root: Path, type_name: str) -> dict | None:
    """What a file of `type_name` holds: the sections the course's style.md gives the kind, or else the
    conventions'. None when neither lists sections for it."""
    style = root / STYLE_FILE
    own = _kind(style.read_text(encoding="utf-8"), type_name) if style.is_file() else None
    entry, source = (own, STYLE_FILE) if own else (_kind(text(), type_name), "conventions")
    if entry is None:
        return None
    sections = re.findall(r"^- \*\*(.+?)\*\*(?::\s*(.+))?$", entry, re.MULTILINE)
    if not sections:
        return None
    return {"from": source, "sections": [{"heading": heading, **({"holds": holds.strip()} if holds else {})}
                                         for heading, holds in sections]}
