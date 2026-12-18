"""Drafts: work in progress kept out of the course until it is accepted (`course draft`).

A draft is a text file whose name ends in `.draft.md`, beside the file it is a draft of: `text/lab-1.draft.md`
for `text/lab-1.md`. Nothing in the course lists it or links to it; `course validate` checks it for errors but
not for blanks, since half-written work is expected. Accepting it puts its text in place of the file's, or, for
a draft of a file the course does not have yet, makes that file and places it in the outline.
"""

import difflib
from pathlib import Path

from course_copilot import homepage
from course_copilot.content import ContentError, current_units, find_node, place
from course_copilot.model import Course
from course_copilot.workspace import (
    TEXT_DIR, draft_path, drafted_path, is_draft, listed_files, scan, text_id, validate,
)


def _paths(root: Path, item: str) -> tuple[Path, Path]:
    """(the file, its draft) for an id, a file name or either path."""
    name = item.removeprefix(f"{TEXT_DIR}/")
    if is_draft(name):
        name = drafted_path(name)
    elif not name.endswith(".md"):
        name = f"{name}.md"
    return root / TEXT_DIR / name, root / TEXT_DIR / draft_path(name)


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def drafts(root: Path, course: Course) -> list[dict]:
    """Every draft: its path, the file it is a draft of, and whether the course has that file yet."""
    root = root.resolve()
    _, report = scan(root, course)
    return [{"draft": draft, "of": drafted_path(draft), "new": not (root / drafted_path(draft)).is_file()}
            for draft in report.drafts]


def start(root: Path, course: Course, item: str) -> dict:
    """Begin a draft of a file the course has: its text copied to `<id>.draft.md`, to work on there."""
    root = root.resolve()
    live, draft = _paths(root, item)
    if not live.is_file():
        raise ContentError(f"the course has no {_rel(root, live)}; create it with `course add` first (it is placed "
                           f"in the outline as an empty file), then start a draft of it")
    if draft.exists():
        raise ContentError(f"{_rel(root, draft)} already exists; work on it, accept it, or delete it to start again")
    draft.write_bytes(live.read_bytes())
    return {"draft": _rel(root, draft), "of": _rel(root, live)}


def diff(root: Path, course: Course, item: str) -> dict:
    """How a draft differs from the file it is a draft of, as a unified diff."""
    root = root.resolve()
    live, draft = _paths(root, item)
    if not draft.is_file():
        raise ContentError(f"there is no draft {_rel(root, draft)}")
    new = not live.is_file()
    old = [] if new else live.read_text(encoding="utf-8").splitlines(keepends=True)
    text = draft.read_text(encoding="utf-8").splitlines(keepends=True)
    lines = list(difflib.unified_diff(old, text, _rel(root, live), _rel(root, draft)))
    added = sum(1 for line in lines if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in lines if line.startswith("-") and not line.startswith("---"))
    return {"draft": _rel(root, draft), "of": _rel(root, live), "new": new, "added": added, "removed": removed,
            "diff": "".join(lines)}


def accept(root: Path, course: Course, item: str, unit: str | None = None, after: str | None = None,
           under: str | None = None) -> dict:
    """Put a draft into the course: its text replaces the file's, or, for a file the course does not have yet,
    becomes that file, placed in the outline with --unit, --after or --under. A draft with errors is refused."""
    root = root.resolve()
    live, draft = _paths(root, item)
    if not draft.is_file():
        raise ContentError(f"there is no draft {_rel(root, draft)}")
    broken = [str(problem) for problem in validate(root).errors if problem.concerns(_rel(root, draft))]
    if broken:
        raise ContentError(f"{_rel(root, draft)} has problems to fix before it can be accepted: " + "; ".join(broken))
    if sum(map(bool, (unit, after, under))) > 1:
        raise ContentError("say where it goes with one of --unit, --after or --under")
    file = _rel(root, live).removeprefix(f"{TEXT_DIR}/")
    result = {"accepted": _rel(root, draft), "into": _rel(root, live)}
    if live.is_file():
        if unit or after or under:
            raise ContentError(f"{_rel(root, live)} is already in the outline; accepting only replaces its text, so "
                               f"move it with `course organize`")
        live.write_bytes(draft.read_bytes())
        draft.unlink()
        homepage.refresh(root, course)  # its title may have changed
        result["replaced"] = True
        return result
    nodes, _ = scan(root, course)
    units = current_units(root)
    after = find_node(nodes, after).file if after else None
    under = find_node(nodes, under).file if under else None
    if file in listed_files(units):
        where = "already listed"
    else:
        where = place(units, file, unit, after, under)  # before moving, so a place that does not exist changes nothing
    draft.rename(live)
    homepage.write(root, course, units)
    result.update({"replaced": False, "id": text_id(file), "placed": where or "Not placed"})
    return result


__all__ = ["accept", "diff", "drafts", "start"]
