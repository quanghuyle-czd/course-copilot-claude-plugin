"""The course homepage, index.md at the root of the course repo, and the outline it holds.

The overview at the top is written by people. "## Contents" is the outline, in the same form as a
reference's in the library: a `### ` heading per unit, then a line per text file, the files that go
with it indented beneath, and tags after ` · ` saying when, whether it is optional, its track and
its topics. Agents change it with `course organize`; `course add` and `course adopt` place what they
make; `course homepage` tidies it and lists, under "Not placed", files that are in no unit.
"""

from pathlib import Path

from course_copilot import frontmatter
from course_copilot.model import Course
from course_copilot.refs.outline import Unit, keep, render_outline
from course_copilot.workspace import HOME_FILE, TEXT_DIR, listed_files, read_contents, scan

CONTENTS = "## Contents"
_OVERVIEW_HINT = "<!-- The course overview: who it is for, what they will be able to do, and how it runs. -->"
_EMPTY = "_Nothing here yet. Add content with `course add` or `course adopt`._"


def _skeleton(course: Course) -> str:
    return frontmatter.join({"type": "course", "title": course.title}, f"# {course.title}\n\n{_OVERVIEW_HINT}\n")


def _with_contents(text: str, lines: list[str]) -> str:
    """`text` with its "## Contents" section replaced by `lines`, or added at the end."""
    rows = text.splitlines()
    try:
        start = next(i for i, row in enumerate(rows) if row.strip() == CONTENTS)
    except StopIteration:
        return f"{text.rstrip()}\n\n{CONTENTS}\n\n" + "\n".join(lines) + "\n"
    end = next((i for i in range(start + 1, len(rows)) if rows[i].startswith("## ")), len(rows))
    after = rows[end:]
    section = [CONTENTS, "", *lines]
    return "\n".join(rows[:start] + section + ([""] + after if after else [])).rstrip() + "\n"


def build(root: Path, course: Course, units: list[Unit] | None = None) -> str:
    """What index.md should hold: its own text, with the outline `units` (by default, the one it has now)
    without files that are gone, and every file in no unit listed under "Not placed"."""
    root = root.resolve()
    path = root / HOME_FILE
    text = path.read_text(encoding="utf-8") if path.is_file() else _skeleton(course)
    nodes, _ = scan(root, course)
    titles = {node.file: node.title for node in nodes}
    if units is None:
        found = read_contents(root)
        units, unplaced = found if found else ([], [])
    else:
        unplaced = (read_contents(root) or ([], []))[1]
    units = keep(units, set(titles))
    placed = set(listed_files(units))
    left = [file for file in unplaced if file in titles and file not in placed]
    left += [node.file for node in nodes if node.file not in placed and node.file not in left]
    lines = render_outline(units, left, lambda file: titles.get(file, file), TEXT_DIR)
    return _with_contents(text, lines or [_EMPTY])


def write(root: Path, course: Course, units: list[Unit] | None = None) -> dict:
    """Write index.md as `build` gives it. Says whether anything changed."""
    path = root / HOME_FILE
    wanted = build(root, course, units)
    changed = not path.is_file() or path.read_text(encoding="utf-8") != wanted
    if changed:
        path.write_text(wanted, encoding="utf-8", newline="\n")
    return {"path": HOME_FILE, "changed": changed}


def refresh(root: Path, course: Course) -> dict:
    """Create index.md if it is missing, and bring its outline up to date with the files."""
    return write(root, course)
