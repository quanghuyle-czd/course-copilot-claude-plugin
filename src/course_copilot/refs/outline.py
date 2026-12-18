"""A reference's outline: its text files grouped into units, in order, with when each part happens.

The outline lives in the reference's index.md, which only the tool writes, under "## Contents": a
`### ` heading per unit, then one line per file, with the parts of a file (a lecture inside a combined
PDF, by its page) and the files that go with it (starter code under its assignment) indented beneath.
Tags after a ` · ` say when, whether it is optional, which track it belongs to and what topics it teaches; a
unit's topics are one `Topics: ` line under its heading. A graded file keeps its `assessment` in its own metadata.

The tool checks only mechanics: the files and pages exist, the shape is right. What a when or an
assessment says is the course's own words, in the vocabulary its library's conventions give.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import PurePosixPath
from urllib.parse import unquote

from course_copilot.markdown import link

# Files nobody has put in a unit yet are listed last under this heading.
NOT_PLACED = "Not placed"
SEPARATOR = " · "
ASSESSMENT = "assessment"
TOPICS_TAG = "topics: "  # on an entry, after its other tags
TOPICS_LINE = "Topics: "  # under a unit's heading
TOPIC_SEPARATOR = ", "
# Derived from a when as `outline` gives it back, never stored; `organize` takes it and leaves it out.
WEEK = "week"

_ENTRY = re.compile(r"^(?P<indent> *)- \[(?P<label>(?:\\.|[^\]\\])*)\]\((?P<target><[^>]+>|[^)\s]+)\)(?P<tags>.*)$")
_HEADING = re.compile(r"^### (?P<title>.+?)\s*$")


@dataclass
class Entry:
    """One line of the outline: a text file (`page` None) or a part of one, by its first page."""

    file: str
    title: str | None = None  # None: the file's own title
    page: int | None = None
    when: str | None = None
    optional: bool = False
    track: str | None = None
    topics: list[str] = field(default_factory=list)
    children: list[Entry] = field(default_factory=list)

    @property
    def parts(self) -> list[Entry]:
        return [child for child in self.children if child.page is not None and child.file == self.file]

    @property
    def items(self) -> list[Entry]:
        return [child for child in self.children if not (child.page is not None and child.file == self.file)]

    @property
    def plain(self) -> bool:
        return not (self.title or self.page or self.when or self.optional or self.track or self.topics
                    or self.children)


@dataclass
class Unit:
    title: str
    entries: list[Entry] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)


def walk(entries: list[Entry]):
    """Every entry, depth first, in order."""
    for entry in entries:
        yield entry
        yield from walk(entry.children)


# --- index.md ---------------------------------------------------------------------------------------------------


def _target(raw: str, text_dir: str) -> tuple[str, int | None] | None:
    raw = raw[1:-1] if raw.startswith("<") else raw
    path, _, fragment = raw.partition("#")
    path = unquote(path)
    if not path.startswith(f"{text_dir}/"):
        return None
    page = re.fullmatch(r"page-(\d+)", fragment)
    return path[len(text_dir) + 1:], int(page.group(1)) if page else None


def _topics(text: str) -> list[str]:
    return [topic.strip() for topic in text.split(TOPIC_SEPARATOR.strip()) if topic.strip()]


def _tags(entry: Entry, text: str) -> None:
    for tag in (part.strip() for part in text.split(SEPARATOR.strip())):
        if tag == "optional":
            entry.optional = True
        elif tag.startswith("track "):
            entry.track = tag[len("track "):].strip()
        elif tag.startswith(TOPICS_TAG):
            entry.topics = _topics(tag[len(TOPICS_TAG):])
        elif tag:
            entry.when = tag


def read_outline(index_text: str, text_dir: str = "text") -> tuple[list[Unit], list[str]] | None:
    """The units an index.md lists and the files it lists as not placed; None if it lists files without units."""
    lines = index_text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == "## Contents")
    except StopIteration:
        return None
    units: list[Unit] = []
    stack: list[tuple[int, Entry]] = []
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        heading = _HEADING.match(line)
        if heading:
            units.append(Unit(heading.group("title")))
            stack = []
            continue
        if units and not units[-1].entries and line.startswith(TOPICS_LINE):
            units[-1].topics = _topics(line[len(TOPICS_LINE):])
            continue
        match = _ENTRY.match(line)
        if not match:
            continue
        if not units:
            return None  # an older index, or a reference that has no units: files only
        target = _target(match.group("target"), text_dir)
        if target is None:
            continue
        entry = Entry(file=target[0], title=re.sub(r"\\(.)", r"\1", match.group("label")), page=target[1])
        _tags(entry, match.group("tags"))
        indent = len(match.group("indent"))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        (stack[-1][1].children if stack else units[-1].entries).append(entry)
        stack.append((indent, entry))
    if not units:
        return None
    unplaced = [entry.file for unit in units if unit.title == NOT_PLACED for entry in walk(unit.entries)]
    return [unit for unit in units if unit.title != NOT_PLACED], list(dict.fromkeys(unplaced))


def render_outline(units: list[Unit], unplaced: list[str], title_of, text_dir: str = "text") -> list[str]:
    """The lines under "## Contents" for an outline; `title_of(file)` gives a file's own title."""
    lines: list[str] = []

    def put(entry: Entry, depth: int) -> None:
        target = f"{text_dir}/{entry.file}" + (f"#page-{entry.page}" if entry.page is not None else "")
        tags = [entry.when] if entry.when else []
        tags += ["optional"] if entry.optional else []
        tags += [f"track {entry.track}"] if entry.track else []
        tags += [TOPICS_TAG + TOPIC_SEPARATOR.join(entry.topics)] if entry.topics else []
        lines.append("  " * depth + "- " + link(entry.title or title_of(entry.file), target)
                     + "".join(SEPARATOR + tag for tag in tags))
        for child in entry.children:
            put(child, depth + 1)

    for unit in units:
        lines += ["", f"### {unit.title}", ""] if lines else [f"### {unit.title}", ""]
        if unit.topics:
            lines += [TOPICS_LINE + TOPIC_SEPARATOR.join(unit.topics), ""]
        for entry in unit.entries:
            put(entry, 0)
    if unplaced:
        lines += ["", f"### {NOT_PLACED}", ""]
        for file in unplaced:
            put(Entry(file), 0)
    return lines


def keep(units: list[Unit], present: set[str]) -> list[Unit]:
    """The outline without the files that are gone; a gone file's own items move up into its place."""

    def kept(entries: list[Entry]) -> list[Entry]:
        result = []
        for entry in entries:
            entry.children = kept(entry.children)
            if entry.file in present:
                result.append(entry)
            elif entry.page is None:
                result += entry.items
        return result

    for unit in units:
        unit.entries = kept(unit.entries)
    return units


# --- packets: a folder's files go with the file placed for it -----------------------------------------------------


def owner(units: list[Unit], file: str) -> Entry | None:
    """Where a file in a folder goes when nobody placed it: under the first placed file in the same top folder
    (crud-app-demo/ with crud-app-demo/README.md), or named like it (src0/ with src0.pdf.md)."""
    top = PurePosixPath(file).parts[0] if "/" in file else None
    if top is None:
        return None
    for unit in units:
        for entry in walk(unit.entries):
            if entry.page is None and entry.file != file and (
                    entry.file.startswith(top + "/") or entry.file.split(".")[0] == top):
                return entry
    return None


def attach(units: list[Unit], unplaced: list[str]) -> list[str]:
    """Put each file of a placed file's folder under it; return the files still placed nowhere."""
    left = []
    for file in unplaced:
        found = owner(units, file)
        if found is None:
            left.append(file)
        else:
            found.children.append(Entry(file))
    return left


# --- organize: the outline as given, checked ---------------------------------------------------------------------

_UNIT_KEYS = {"title", "topics", "items"}
_ITEM_KEYS = {"file", "title", "when", WEEK, "optional", "track", "topics", "parts", "items", ASSESSMENT}
_PART_KEYS = {"title", "page", "when", WEEK, "optional", "track", "topics"}


# --- weeks: derived from a when, for comparing courses dated by day with courses dated by week ---------------------

_WEEK_WHEN = re.compile(r"week\s+(\d+)\b", re.IGNORECASE)
_DATE_WHEN = re.compile(r"(\d{4}-\d{2}-\d{2})(?!\d)")


def as_date(value: object) -> date | None:
    """A date written as one (2025-01-06, or YAML's date), else None."""
    if isinstance(value, date):
        return value
    found = _DATE_WHEN.match(str(value).strip()) if value is not None else None
    try:
        return date.fromisoformat(found.group(1)) if found else None
    except ValueError:
        return None


def week_of(when: object, starts: date | None) -> int | None:
    """The week of the course a when falls in: N for `week N ...`, and for a when that starts with a date, its
    calendar week (Monday to Sunday) counted from the one holding `starts` as week 1 (0 or less before it).
    None for anything else, and for a date when the course has no `starts`."""
    if not isinstance(when, (str, date)):
        return None
    found = _WEEK_WHEN.match(str(when).strip())
    if found:
        return int(found.group(1))
    day = as_date(when)
    if day is None or starts is None:
        return None
    monday = day - timedelta(days=day.weekday())
    return (monday - (starts - timedelta(days=starts.weekday()))).days // 7 + 1


def with_weeks(assessment: dict, starts: date | None) -> dict:
    """An assessment with the week of each due `at` beside it, derived as `week_of` gives it."""
    due = assessment.get("due")
    if not isinstance(due, list):
        return assessment
    entries = []
    for entry in due:
        week = week_of(entry.get("at"), starts) if isinstance(entry, dict) else None
        entries.append({**{key: value for key, value in entry.items() if key != WEEK}, WEEK: week}
                       if week is not None else entry)
    return {**assessment, "due": entries}


def without_weeks(assessment: object) -> object:
    """An assessment as given back by `outline`, without the weeks it derived: they are never stored."""
    if not isinstance(assessment, dict) or not isinstance(assessment.get("due"), list):
        return assessment
    return {**assessment, "due": [{key: value for key, value in entry.items() if key != WEEK}
                                  if isinstance(entry, dict) and "at" in entry else entry
                                  for entry in assessment["due"]]}


def _plain(value: object) -> object:
    """A value as JSON can hold it: a date YAML read as one becomes its ISO text again."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value.isoformat() if hasattr(value, "isoformat") else value


def check_outline(data: object, files: dict[str, set[int]]) -> tuple[list[Unit], dict[str, dict | None], list[str]]:
    """Read an outline as `course refs organize` takes it: (units, assessment by file, problems).

    `files` maps each text file of the reference to the pages it has. Every problem is listed, so they
    can all be fixed at once. A file may be listed more than once; its assessment is given once.
    """
    problems: list[str] = []
    assessments: dict[str, dict | None] = {}
    if not isinstance(data, dict) or not isinstance(data.get("units"), list) or not data["units"]:
        return [], {}, ["the outline is a mapping with `units:`, a list of units, each with a title and items"]
    if set(data) - {"units"}:
        problems.append(f"unknown keys at the top: {', '.join(sorted(set(data) - {'units'}))}; use units")

    def known(where: str, raw: dict, keys: set[str]) -> None:
        if set(raw) - keys:
            problems.append(f"{where}: unknown keys: {', '.join(sorted(set(raw) - keys))}")

    def words(value: object) -> str:
        return " ".join(str(value).split())

    def topics(where: str, raw: dict) -> list[str]:
        given = raw.get("topics")
        if given is None:
            return []
        if not isinstance(given, list) or not all(isinstance(topic, str) and words(topic) for topic in given):
            problems.append(f"{where}: topics is a list of short words, such as [joins, normalization]")
            return []
        found = [words(topic) for topic in given]
        for topic in found:
            if TOPIC_SEPARATOR.strip() in topic or SEPARATOR.strip() in topic:
                problems.append(f"{where}: topic '{topic}' must be some words without "
                                f"'{TOPIC_SEPARATOR.strip()}' or '{SEPARATOR.strip()}'")
        return list(dict.fromkeys(found))

    def tags(where: str, raw: dict, entry: Entry) -> None:
        for key in ("when", "track"):
            if raw.get(key) is not None:
                text = words(raw[key])
                if not text or SEPARATOR.strip() in text:
                    problems.append(f"{where}: {key} '{raw[key]}' must be some words without '{SEPARATOR.strip()}'")
                elif key == "when" and text.casefold().startswith(TOPICS_TAG.strip()):
                    problems.append(f"{where}: a when cannot start with '{TOPICS_TAG.strip()}'; give topics as topics:")
                setattr(entry, key, text or None)
        entry.topics = topics(where, raw)
        if raw.get("optional") is not None and not isinstance(raw["optional"], bool):
            problems.append(f"{where}: optional is true or false")
        entry.optional = raw.get("optional") is True

    def item(where: str, raw: object) -> Entry | None:
        if not isinstance(raw, dict) or not raw.get("file"):
            problems.append(f"{where}: an item is a mapping with at least `file:`")
            return None
        known(where, raw, _ITEM_KEYS)
        file = str(raw["file"]).removeprefix("text/")
        where = f"{where} ({file})"
        if file not in files:
            problems.append(f"{where}: not a text file of this reference")
        entry = Entry(file=file, title=words(raw["title"] if raw.get("title") is not None else "") or None)
        tags(where, raw, entry)
        for number, part in enumerate(raw.get("parts") or [], 1):
            spot = f"{where} part {number}"
            if not isinstance(part, dict):
                problems.append(f"{spot}: a part is a mapping with title and page")
                continue
            known(spot, part, _PART_KEYS)
            child = Entry(file=file, title=words(part.get("title") or "") or None)
            if child.title is None:
                problems.append(f"{spot}: give the part a title")
            page = part.get("page")
            if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                problems.append(f"{spot}: page is the number of the page it starts on")
            elif file in files and page not in files[file]:
                problems.append(f"{spot}: '{file}' has no page {page}")
            else:
                child.page = page
            tags(spot, part, child)
            entry.children.append(child)
        for number, sub in enumerate(raw.get("items") or [], 1):
            child = item(f"{where} item {number}", sub)
            if child is not None:
                entry.children.append(child)
        if ASSESSMENT in raw:
            if file in assessments:
                problems.append(f"{where}: its assessment is already given; give it once, where the file is listed")
            elif raw[ASSESSMENT] is not None and not isinstance(raw[ASSESSMENT], dict):
                problems.append(f"{where}: assessment is a mapping, such as due: and graded:")
            else:
                assessments[file] = without_weeks(_plain(raw[ASSESSMENT]))
        return entry

    units: list[Unit] = []
    titles: set[str] = set()
    for number, raw in enumerate(data["units"], 1):
        where = f"unit {number}"
        if not isinstance(raw, dict):
            problems.append(f"{where}: a unit is a mapping with title and items")
            continue
        known(where, raw, _UNIT_KEYS)
        title = words(raw.get("title") or "")
        if not title:
            problems.append(f"{where}: give the unit a title")
        elif title == NOT_PLACED:
            problems.append(f"{where}: '{NOT_PLACED}' is the tool's own heading for files in no unit")
        elif title in titles:
            problems.append(f"{where}: another unit is already called '{title}'")
        titles.add(title)
        unit = Unit(title or f"Unit {number}", topics=topics(where, raw))
        for count, sub in enumerate(raw.get("items") or [], 1):
            entry = item(f"{where} item {count}", sub)
            if entry is not None:
                unit.entries.append(entry)
        units.append(unit)
    return units, assessments, problems


def _tags_data(entry: Entry, starts: date | None) -> dict:
    found: dict = {}
    if entry.when:
        found["when"] = entry.when
        week = week_of(entry.when, starts)
        if week is not None:
            found[WEEK] = week
    if entry.track:
        found["track"] = entry.track
    if entry.optional:
        found["optional"] = True
    if entry.topics:
        found["topics"] = list(entry.topics)
    return found


def as_data(units: list[Unit], assessment_of, starts: date | None = None) -> dict:
    """An outline in the form `course refs organize` takes; `assessment_of(file)` gives a file's assessment.
    Files a folder's rule would put back where they are anyway (see `owner`) are left out. Each when, and each
    due `at` of an assessment, that gives a week (`week_of`, with the course's first day `starts`) has it beside it
    as `week`, which `organize` leaves out."""
    given: set[str] = set()

    def one(entry: Entry, parent: Entry | None) -> dict | None:
        if parent is not None and entry.plain and owner(units, entry.file) is parent:
            return None
        found: dict = {"file": entry.file}
        if entry.title:
            found["title"] = entry.title
        found.update(_tags_data(entry, starts))
        if entry.parts:
            found["parts"] = [{"title": part.title, "page": part.page, **_tags_data(part, starts)}
                              for part in entry.parts]
        items = [child for child in (one(sub, entry) for sub in entry.items) if child]
        if items:
            found["items"] = items
        graded = assessment_of(entry.file) if entry.file not in given else None
        if graded:
            found[ASSESSMENT] = with_weeks(graded, starts)
            given.add(entry.file)
        return found

    return {"units": [{"title": unit.title, **({"topics": list(unit.topics)} if unit.topics else {}),
                       "items": [one(entry, None) for entry in unit.entries]} for unit in units]}


# --- topics: what a unit, an item or a part teaches, as the library's conventions name it ------------------------


def topic_key(topic: str) -> str:
    """How topics are matched: ignoring case and spacing."""
    return " ".join(topic.split()).casefold()


def tagged(units: list[Unit]):
    """(unit, entry or None for the unit itself, topics) for every place an outline names topics, in order."""
    for unit in units:
        if unit.topics:
            yield unit, None, unit.topics
        for entry in walk(unit.entries):
            if entry.topics:
                yield unit, entry, entry.topics


def listed(units: list[Unit], entries: list[Entry], parent: Entry | None = None):
    """Each entry and those under it, depth first, without the files a folder's rule puts under their file."""
    for entry in entries:
        if parent is not None and entry.plain and owner(units, entry.file) is parent:
            continue
        yield entry
        yield from listed(units, entry.children, entry)


def teaching(units: list[Unit], topic: str) -> list[tuple[Unit, bool, list[Entry]]]:
    """Where an outline teaches a topic: (unit, whether the unit itself carries it, the entries it applies to). A
    unit's topics apply to everything listed in it; an item's to it and what is under it; a part's to that part."""
    wanted = topic_key(topic)
    found = []
    for unit in units:
        if any(topic_key(each) == wanted for each in unit.topics):
            found.append((unit, True, list(listed(units, unit.entries))))
            continue
        entries: list[Entry] = []
        seen: set[int] = set()
        for entry in listed(units, unit.entries):
            if any(topic_key(each) == wanted for each in entry.topics):
                for one in [entry, *listed(units, entry.children, entry)]:
                    if id(one) not in seen:
                        seen.add(id(one))
                        entries.append(one)
        if entries:
            found.append((unit, False, entries))
    return found
