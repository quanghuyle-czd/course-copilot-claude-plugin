"""What each part of a course teaches, and which graded or practice work checks it (`course coverage`).

Derived each time from two metadata fields: `objectives`, on what teaches, and `covers`, on what checks. `covers` lists
the ids of the files whose teaching is checked, or gives with each id the questions that check it. This only joins the
two; whether an objective is checked well enough is for a reader to judge from the questions.
"""

from __future__ import annotations

from pathlib import Path

from course_copilot import workspace
from course_copilot.content import outline
from course_copilot.model import Course
from course_copilot.outline import ASSESSMENT

COVERS, OBJECTIVES = "covers", "objectives"


def _covered(value) -> dict[str, list[str]]:
    """The ids in a `covers` field, each with its questions, if they are given."""
    if isinstance(value, dict):
        return {str(key): [str(one) for one in questions] if isinstance(questions, list) else [str(questions)] if questions else []
                for key, questions in value.items()}
    return {str(one): [] for one in (value if isinstance(value, list) else [value] if value else [])}


def _times(units: list[dict]) -> dict[str, dict]:
    """When each file happens: its own `when`, or that of the file it is under. The first place it is listed counts."""
    times: dict[str, dict] = {}

    def walk(items: list[dict], above: dict) -> None:
        for item in items:
            own = {key: item[key] for key in ("when", "week") if key in item} or above
            if "file" in item:
                times.setdefault(item["file"], own)
            walk(item.get("items", []), own)

    for unit in units:
        walk(unit.get("items", []), {})
    return times


def coverage(root: Path, course: Course) -> dict:
    """Every file with objectives, in the outline's order, with what checks it; then what is left over."""
    found = outline(root, course, with_meta=True)
    times = _times(found["outline"]["units"])
    files = {Path(file["path"]).relative_to(workspace.TEXT_DIR).as_posix(): file for file in found["files"]}
    names = {file["id"]: name for name, file in files.items()} | {name: name for name in files}
    checks: dict[str, list[dict]] = {}
    unknown, unread = [], []
    for name, file in files.items():
        meta = file.get("meta", {})
        graded = meta.get(ASSESSMENT)
        if isinstance(graded, dict) and graded.get("retry_of"):
            continue  # it checks what the first one does
        if not meta.get(COVERS):  # absent, or blank as `course add` leaves it
            if graded:
                unread.append(file["id"])
            continue
        for target, questions in _covered(meta[COVERS]).items():
            if target not in names:
                unknown.append({"file": file["id"], COVERS: target})
                continue
            taught, checked = times.get(names[target], {}).get("week"), times.get(name, {}).get("week")
            early = {"before_taught": True} if taught and checked and checked < taught else {}
            checks.setdefault(names[target], []).append(
                {"file": file["id"], **times.get(name, {}), **early, **({"questions": questions} if questions else {})})
    taught = [{"id": file["id"], **times.get(name, {}), OBJECTIVES: file["meta"][OBJECTIVES], "checked_by": checks.get(name, [])}
              for name, file in files.items()
              if file.get("meta", {}).get(OBJECTIVES) and not file["meta"].get(ASSESSMENT) and COVERS not in file["meta"]]
    return {"never_checked": [one["id"] for one in taught if not one["checked_by"]], "taught": taught,
            **({"covers_unknown_files": unknown} if unknown else {}), **({"without_covers": unread} if unread else {})}
