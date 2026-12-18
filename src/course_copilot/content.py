"""Create text files, place them in the course's outline, and work out what links to what.

Order lives in the outline in index.md (see `workspace`), so nothing is ever renamed to move
it: `course organize` rewrites the outline, and `course add` and `course adopt` place what they make.
"""

from pathlib import Path

from course_copilot import assessment, frontmatter, homepage
from course_copilot.errors import CourseCopilotError
from course_copilot.ids import ID_PATTERN, slugify
from course_copilot.markdown import with_title
from course_copilot.model import CORE_FIELDS, Course
from course_copilot.refs.outline import (ASSESSMENT, NOT_PLACED, Entry, Unit, as_data, as_date, check_outline,
                                         walk as walk_entries)
from course_copilot.workspace import (CONTEXT_FILE, DRAFT_SUFFIX, HOME_FILE, MANIFEST, STYLE_FILE, TEXT_DIR, Node,
                                      Report, in_order, listed_files, own_titles, read_contents, scan, taken_ids,
                                      text_id, top_node)


class ContentError(CourseCopilotError):
    """A problem with the course's content or with what was asked of it."""


def find_node(nodes: list[Node], key: str) -> Node:
    """A text file by its id or its path (`text/x.md`, or `x.md` as the outline names it)."""
    for node in nodes:
        if key in (node.id, node.path, node.file):
            return node
    raise ContentError(f"nothing in this course has the id or path '{key}'; `course outline` lists what there is")


def check_type(course: Course, type_name: object) -> None:
    if type_name not in course.item_types:
        raise ContentError(f"'{type_name}' is not a type declared in {MANIFEST} (types: {', '.join(course.item_types)})")


def choose_id(title: str, type_name: str, taken: set[str], explicit: str | None = None, prefix: str | None = None) -> str:
    """An id for something new: a slug of its title, unique in the course.

    A title that is already taken, such as "Assignment" in every week, is named after `prefix`
    when one is given (the unit it goes in: `week-3-assignment`), then numbered.
    """
    if explicit:
        if not all(ID_PATTERN.match(part) for part in explicit.split("/")):
            raise ContentError(f"'{explicit}' is not a valid id; use lowercase letters, digits and hyphens")
        if explicit in taken:
            raise ContentError(f"id '{explicit}' is already used by {TEXT_DIR}/{explicit}.md; choose another")
        return explicit
    base = slugify(title)
    if not base:
        # A title with no Latin letters or digits: named after its type, numbered; the title is kept in its heading.
        number = 1
        while f"{type_name}-{number}" in taken:
            number += 1
        return f"{type_name}-{number}"
    if base not in taken:
        return base
    scoped = slugify(f"{prefix} {title}") if prefix else None
    if scoped and scoped not in taken:
        return scoped
    stem = scoped or base
    number = 2
    while f"{stem}-{number}" in taken:
        number += 1
    return f"{stem}-{number}"


def write_item(root: Path, course: Course, type_name: str, title: str, new_id: str,
               extra: dict | None = None, body: str | None = None, draft: bool = False) -> str:
    """Write one text file, `text/<id>.md` (or `text/<id>.draft.md` for a draft). Returns its path.

    Its metadata block gives its type, then the type's required fields, blank until they are
    filled in, then `extra`. Its text is `body`, or just its heading: what a file of each type holds is
    said in style.md. Only what the path and heading cannot say goes in the metadata: the id is the
    path, the title is the first heading (added, or set, if `body` lacks it).
    """
    meta = {"type": type_name}
    meta.update({name: None for name in course.spec(type_name).required})
    meta.update({key: value for key, value in (extra or {}).items() if key not in CORE_FIELDS})
    text = with_title(body, title) if body is not None else f"# {title}\n"
    target = root / TEXT_DIR / (f"{new_id}{DRAFT_SUFFIX}" if draft else f"{new_id}.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(frontmatter.join(meta, text), encoding="utf-8", newline="\n")
    return target.relative_to(root).as_posix()


# --- the outline -----------------------------------------------------------------------------------------------


def current_units(root: Path) -> list[Unit]:
    found = read_contents(root)
    return found[0] if found else []


def _locate(units: list[Unit], file: str) -> tuple[list[Entry], int] | None:
    """The list an entry for `file` sits in, and its position there."""
    def search(entries: list[Entry]) -> tuple[list[Entry], int] | None:
        for position, entry in enumerate(entries):
            if entry.file == file and entry.page is None:
                return entries, position
            if found := search(entry.children):
                return found
        return None

    for unit in units:
        if found := search(unit.entries):
            return found
    return None


def place(units: list[Unit], file: str, unit_title: str | None = None, after: str | None = None,
          under: str | None = None) -> str | None:
    """Put `file` in the outline: after another file's entry, under another file, or at the end of a unit
    (made if there is none of that title). Returns where it went, or None to leave it in no unit."""
    if after:
        found = _locate(units, after)
        if found is None:
            raise ContentError(f"'{after}' is not in the outline, so nothing can go after it")
        entries, position = found
        entries.insert(position + 1, Entry(file))
        return f"after {after}"
    if under:
        found = _locate(units, under)
        if found is None:
            raise ContentError(f"'{under}' is not in the outline, so nothing can go under it")
        entries, position = found
        entries[position].children.append(Entry(file))
        return f"under {under}"
    if unit_title:
        if unit_title == NOT_PLACED:
            raise ContentError(f"'{NOT_PLACED}' is the tool's own heading for files in no unit; name a unit")
        unit = next((unit for unit in units if unit.title == unit_title), None)
        if unit is None:
            unit = Unit(unit_title)
            units.append(unit)
        unit.entries.append(Entry(file))
        return f"unit {unit_title}"
    return None


def _file_key(value: object) -> object:
    """A file as an outline may name it (its id, `x.md` or `text/x.md`) as the outline stores it: `x.md`."""
    if not isinstance(value, str):
        return value
    value = value.removeprefix(f"{TEXT_DIR}/")
    return value if value.endswith(".md") else f"{value}.md"


def _normalize(data: object) -> object:
    """An outline with every `file` written as the outline stores it."""
    if isinstance(data, dict):
        return {key: (_file_key(value) if key == "file" else _normalize(value)) for key, value in data.items()}
    if isinstance(data, list):
        return [_normalize(value) for value in data]
    return data


def _files_with_pages(root: Path, nodes: list[Node]) -> dict[str, set[int]]:
    from course_copilot.refs.store import page_blocks

    files: dict[str, set[int]] = {}
    for node in nodes:
        try:
            body = frontmatter.split((root / node.path).read_text(encoding="utf-8"))[1]
        except (OSError, ValueError):
            body = ""
        files[node.file] = set(page_blocks(body))
    return files


def check(root: Path, course: Course, data: object, extra_files: dict[str, set[int]] | None = None
          ) -> tuple[list[Unit], dict[str, dict | None]]:
    """Read an outline as `course organize` takes it, or raise with every problem in it."""
    nodes, _ = scan(root, course)
    files = _files_with_pages(root, nodes) | (extra_files or {})
    units, assessments, problems = check_outline(_normalize(data), files)
    problems = [problem.replace("not a text file of this reference", f"not a file in {TEXT_DIR}/")
                for problem in problems]
    if problems:
        raise ContentError("the outline was not written; fix these and give it again:\n- " + "\n- ".join(problems))
    return own_titles(units), assessments


def write_outline(root: Path, course: Course, units: list[Unit], assessments: dict[str, dict | None]) -> None:
    """Set each listed file's assessment (None clears it) and write the outline into index.md."""
    for file, graded in assessments.items():
        path = root / TEXT_DIR / file
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
        if graded:
            meta[ASSESSMENT] = graded
        else:
            meta.pop(ASSESSMENT, None)
        path.write_text(frontmatter.join(meta, body), encoding="utf-8", newline="\n")
    homepage.write(root, course, units)


def organize(root: Path, course: Course, data: object) -> dict:
    """Replace the course's outline with `data`, as `outline` gives it back. Checked whole first: with any
    problem nothing is written. A file given an `assessment` has it set (null clears it); one given none
    keeps whatever it has. Files left out are listed under "Not placed". An assessment whose form cannot be
    searched is still written, and said under `warnings`."""
    root = root.resolve()
    units, assessments = check(root, course, data)
    write_outline(root, course, units, assessments)
    kinds, files = assessment.declared_kinds(course.details), {node.file for node in scan(root, course)[0]}
    warnings = [f"{TEXT_DIR}/{file}: assessment: {problem}" for file, graded in assessments.items()
                for problem in assessment.problems(graded, kinds, files)]
    return {**summary(root), **({"warnings": warnings} if warnings else {})}


def summary(root: Path) -> dict:
    found = read_contents(root) or ([], [])
    return {"units": [{"title": unit.title, "files": len({entry.file for entry in walk_entries(unit.entries)})}
                      for unit in found[0]], "unplaced": found[1]}


def outline(root: Path, course: Course, with_meta: bool = False) -> dict:
    """The course's outline as `organize` takes it, the files in no unit, and every file in outline order."""
    root = root.resolve()
    nodes, report = scan(root, course)
    units, listed_unplaced = read_contents(root) or ([], [])
    by_file = {node.file: node for node in nodes}

    def assessment_of(file: str) -> dict | None:
        node = by_file.get(file)
        value = node.meta.get(ASSESSMENT) if node else None
        return value if isinstance(value, dict) and value else None

    placed = set(listed_files(units))
    # In the order the homepage lists them under "Not placed", then any it does not list yet.
    unplaced = list(dict.fromkeys([file for file in listed_unplaced if file in by_file and file not in placed]
                                  + [node.file for node in nodes if node.file not in placed]))
    ordered = [node for node in in_order(nodes, units) if node.file in placed] + [by_file[file] for file in unplaced]
    result = {
        "title": course.title,
        "types": course.item_types,
        "drafts": [draft.removeprefix(f"{TEXT_DIR}/") for draft in report.drafts],
        "outline": as_data(units, assessment_of, as_date(course.details.get("starts"))),
        "unplaced": unplaced,
        "files": [node.as_dict(with_meta) for node in ordered],
    }
    if report.errors:
        result["problems"] = len(report.errors)
        result["note"] = "some files have problems, so this outline may be incomplete; run `course validate` to see them"
    return result


# --- adding one file -------------------------------------------------------------------------------------------


def add_item(root: Path, course: Course, type_name: str, title: str, unit: str | None = None,
             after: str | None = None, under: str | None = None, item_id: str | None = None) -> dict:
    """Create a text file of a type, with its heading and metadata block, and place it in the outline."""
    root = root.resolve()
    check_type(course, type_name)
    if type_name == "calendar":
        # A calendar is the term's dates, which nothing here can know: it comes from a kit or is written out.
        raise ContentError("a calendar holds the term's dates: get one from a kit with `course kit apply <kit> "
                           "--term <term>`, or write text/calendar.md with type: calendar, term, starts and ends")
    if sum(map(bool, (unit, after, under))) > 1:
        raise ContentError("say where it goes with one of --unit, --after or --under")
    nodes, found = scan(root, course)
    units = current_units(root)
    after = find_node(nodes, after).file if after else None
    under = find_node(nodes, under).file if under else None
    new_id = choose_id(title, type_name, taken_ids(nodes, found), item_id, unit)
    file = f"{new_id}.md"
    where = place(units, file, unit, after, under)  # before writing, so a place that does not exist writes nothing
    path = write_item(root, course, type_name, title, new_id)
    homepage.write(root, course, units)
    result = {"id": new_id, "type": type_name, "path": path, "placed": where or NOT_PLACED}
    if where is None:
        result["note"] = (f"listed under \"{NOT_PLACED}\"; give --unit, --after or --under next time, or place it "
                          f"with `course organize`")
    return result


# --- links -----------------------------------------------------------------------------------------------------


def link_map(root: Path, course: Course) -> list[dict]:
    """For every text file and the files at the top: what it links to, what links to it, and its references."""
    root = root.resolve()
    nodes, _ = scan(root, course)
    report = Report(root=root)
    files = in_order(nodes, current_units(root))
    files += [node for name in (HOME_FILE, CONTEXT_FILE, STYLE_FILE) if (node := top_node(root, name, report))]
    known = {node.path for node in files}
    links_to = {node.path: list(dict.fromkeys(path for path in node.links if path in known and path != node.path))
                for node in files}
    linked_from: dict[str, list[str]] = {node.path: [] for node in files}
    for source, targets in links_to.items():
        for target in targets:
            linked_from[target].append(source)
    result = []
    for node in files:
        references = node.meta.get("references")
        result.append({"id": node.id, "title": node.title, "type": node.type, "path": node.path,
                       "links_to": links_to[node.path], "linked_from": linked_from[node.path],
                       "references": references if isinstance(references, list) else []})
    return result


__all__ = ["COURSE_WIDE", "ContentError", "add_item", "check", "check_type", "choose_id", "current_units", "find_node", "link_map",
           "organize", "outline", "place", "place_course_wide", "summary", "text_id", "write_item", "write_outline"]


COURSE_WIDE = "Course-wide"


def place_course_wide(root: Path, course: Course, files: list[str]) -> list[str]:
    """Put course-wide documents (`text/` paths or files as the outline names them) that the outline does not
    list yet in its "Course-wide" unit, made first if there is none. Returns the files placed."""
    root = root.resolve()
    units = current_units(root)
    listed = set(listed_files(units))
    new = [file for file in (path.removeprefix(f"{TEXT_DIR}/") for path in files)
           if file.endswith(".md") and file not in listed and (root / TEXT_DIR / file).is_file()]
    if new:
        unit = next((unit for unit in units if unit.title == COURSE_WIDE), None)
        if unit is None:
            unit = Unit(COURSE_WIDE)
            units.insert(0, unit)
        unit.entries += [Entry(file) for file in new]
    homepage.write(root, course, units)
    return new
