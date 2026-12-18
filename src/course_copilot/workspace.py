"""Locate, read and check a course repo. A course repo is any folder holding course.yaml.

A course is laid out like a reference in the library:

- `text/`: every piece of the course as a markdown file, `<id>.md`, content and course-wide
  documents (syllabus, schedule, policies) alike. Each starts with a metadata block giving its
  type. A file in a folder of its own (`text/lab-1/starter.md`) has that path as its id. A file whose name
  ends in `.draft.md` is a draft: work in progress, not part of the course until it is accepted
  (`course draft accept`), which puts it in place of the file it is a draft of.
- `raw/`: the originals that text was converted from, kept because conversion loses layout.
- `media/`: pictures, recordings and other files the text links to.
- `index.md`: the homepage. Its overview is written by people; its "## Contents" is the outline:
  the course's units in order, each a `### ` heading, then one line per file, with the files that
  go with one (a solution under its assignment) indented beneath, and tags saying when, whether
  it is optional, its track and its topics. Order lives here and nowhere else.
- `context.md` and `style.md`: what the course is and how it is taught, read first.

Each fact is stored once: a file's path gives its id, its first heading gives its title, and
its place in the outline gives its order.

Problems come in two grades. Errors break the structure the tool relies on: a missing or
unreadable metadata block, an undeclared type. Warnings are gaps a course fills in as
it goes: required fields still blank, links to files that do not exist yet, a title missing,
files not yet in the outline, an assessment whose form cannot be searched.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from course_copilot import assessment, frontmatter
from course_copilot.markdown import first_h1, relative_links, same_words, spaced_links
from course_copilot.model import Course
from course_copilot.refs.outline import ASSESSMENT, NOT_PLACED, Unit, read_outline, walk as walk_entries

MANIFEST = "course.yaml"
HOME_FILE = "index.md"  # at the course root: the homepage, holding the outline
TEXT_DIR = "text"
RAW_DIR = "raw"
MEDIA_DIR = "media"
# What the course is and how its parts fit together: read first, beside index.md.
CONTEXT_FILE = "context.md"
# How the course is written and taught: read before writing anything new.
STYLE_FILE = "style.md"
TOP_FILES = (CONTEXT_FILE, STYLE_FILE)


@dataclass(frozen=True)
class Problem:
    """One thing wrong with a course, and the file or setting it is about.

    `path` is relative to the course root: a file, a folder, or course.yaml for its settings.
    `involves` names other files the problem is also about. Code reads these fields; people and
    agents read `str(problem)`, `<path>: <message>`.
    """

    path: str
    message: str
    involves: tuple[str, ...] = ()

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"

    def concerns(self, rel: str) -> bool:
        """Whether the problem is about the file at `rel`, or a folder holding it."""
        return any(rel == path or rel.startswith(path + "/") for path in (self.path, *self.involves))


@dataclass
class Report:
    root: Path
    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    items: int = 0
    drafts: list[str] = field(default_factory=list)  # paths of the drafts, which are not part of the course

    @property
    def ok(self) -> bool:
        return not self.errors

    def error(self, path: str, message: str, involves: tuple[str, ...] = ()) -> None:
        """Record something that breaks the structure the tool relies on."""
        self.errors.append(Problem(path, message, involves))

    def warn(self, path: str, message: str) -> None:
        """Record a gap the course fills in as it goes."""
        self.warnings.append(Problem(path, message))

    def as_dict(self) -> dict:
        return {"ok": self.ok, "root": str(self.root), "errors": [str(problem) for problem in self.errors],
                "warnings": [str(problem) for problem in self.warnings], "items": self.items, "drafts": self.drafts}


@dataclass
class Node:
    """One file of the course: a text file, or the homepage, context or style."""

    id: str  # its path under text/ without .md; for the files at the top, their name without .md
    title: str
    type: str
    path: str  # relative to the course root
    meta: dict = field(default_factory=dict)
    links: list[str] = field(default_factory=list)  # markdown files it links to, relative to the root

    @property
    def file(self) -> str:
        """Its name as the outline gives it: the path under text/."""
        return self.path.removeprefix(f"{TEXT_DIR}/")

    def as_dict(self, with_meta: bool = False) -> dict:
        entry = {"id": self.id, "title": self.title, "type": self.type, "path": self.path}
        if with_meta:
            entry["meta"] = {key: value for key, value in self.meta.items()
                             if key not in ("id", "title", "type")}
        return entry


def find_root(start: Path) -> Path | None:
    """Walk up from `start` to the nearest folder containing course.yaml."""
    start = start.resolve()
    for folder in (start, *start.parents):
        if (folder / MANIFEST).is_file():
            return folder
    return None


def load_course(root: Path) -> Course:
    data = yaml.safe_load((root / MANIFEST).read_text(encoding="utf-8"))
    return Course.model_validate({} if data is None else data)


def _blank(value: object) -> bool:
    return value is None or value == "" or value == [] or value == {}


DRAFT_SUFFIX = ".draft.md"


def is_draft(path: str) -> bool:
    """Whether a text file is a draft, work in progress kept out of the course: its name ends in .draft.md."""
    return path.endswith(DRAFT_SUFFIX)


def draft_path(file: str) -> str:
    """The draft of a text file, by name: `lab-1.md` -> `lab-1.draft.md`."""
    return file.removesuffix(".md") + DRAFT_SUFFIX


def drafted_path(draft: str) -> str:
    """The file a draft is a draft of: `lab-1.draft.md` -> `lab-1.md`."""
    return draft.removesuffix(DRAFT_SUFFIX) + ".md"


def is_placeholder(body: str) -> bool:
    """Whether a file has nothing written under its heading yet (comments aside): a slot in the outline."""
    rest = re.sub(r"<!--.*?-->", "", re.sub(r"^# .*$", "", body, count=1, flags=re.M), flags=re.S)
    return not rest.strip()


# Where a file came from, in the words the reference library uses: `url`, where it is online (never a path on
# someone's computer), `original`, the original kept under raw/, linked from the file, and, on a stub, `pending`, what
# is needed to bring the material in. Never how it was fetched or converted.
def is_stub(meta: dict) -> bool:
    """Whether a file stands for material not brought in yet: its metadata says what is pending."""
    return bool(meta.get("pending"))


def taken_ids(nodes: list["Node"], report: "Report") -> set[str]:
    """The ids a new file may not take: the course's files, and the files its drafts are drafts of."""
    return {node.id for node in nodes} | {text_id(drafted_path(draft)) for draft in report.drafts}


def text_id(path: str) -> str:
    """A text file's id from its path under the course root or under text/."""
    return path.removeprefix(f"{TEXT_DIR}/").removesuffix(".md")


def _fill(node: Node, root: Path, course: Course, report: Report) -> None:
    """Read a text file into its node, reporting anything that breaks the rules.

    Nothing is stored twice. The path gives the id and the first heading gives the title, so
    neither belongs in the metadata block, which gives the type and the rest. Fields
    left over from before, such as an `id` line, are accepted when they agree and warned about
    when they do not.
    """
    path = root / node.path
    rel = node.path
    try:
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        report.error(rel, str(exc))
        return
    node.meta = meta

    heading = first_h1(body)
    stated = meta["title"].strip() if isinstance(meta.get("title"), str) and meta["title"].strip() else None
    node.title = heading or stated or node.id
    if not heading and not stated:
        report.warn(rel, "no title; start the text with a `# heading`")
    elif heading and stated and not same_words(heading, stated):
        report.warn(rel, f"the heading says '{heading}' but the metadata block says title '{stated}'; "
                         f"the heading is the title, so remove the `title` line")
    if "id" in meta and meta["id"] != node.id:
        report.warn(rel, f"the metadata block says id '{meta['id']}' but the path makes it '{node.id}'; "
                         f"the path is the id, so remove the `id` line")

    if not meta:
        report.error(rel, "no metadata block; it must start with one giving its type")
        collect_links(node, body, root, report)
        return
    declared = meta.get("type")
    if declared in course.item_types:
        node.type = declared
    else:
        report.error(rel, f"type '{declared}' is not a type declared in {MANIFEST} "
                          f"(declared: {', '.join(course.item_types)})")
    # Required fields wait while a file has no content yet: a placeholder (nothing under its heading), a stub
    # waiting for material (`pending`), or a draft, which is half-written by nature.
    if node.type and not (is_draft(rel) or is_placeholder(body) or is_stub(meta)):
        for name in course.spec(node.type).required:
            if _blank(meta.get(name)):
                report.warn(rel, f"'{name}' is required for type '{node.type}'")

    references = meta.get("references")
    if references is not None and not (isinstance(references, list) and all(isinstance(r, str) for r in references)):
        report.error(rel, "references must be a list of reference ids")

    collect_links(node, body, root, report)


def collect_links(node: Node, body: str, root: Path, report: Report) -> None:
    """Check every relative link in a file and record the markdown files it leads to.

    A link to anything in the repo must lead somewhere: another file, a picture, a folder. A link
    may not leave the repo, such as into the reference library or a downloads folder: it works on
    one machine only, so what it points at belongs in the course's media/.
    """
    root = root.resolve()
    folder = (root / node.path).parent
    for target in spaced_links(body):
        report.warn(node.path, f"link to '{target}' has a space in its target, so markdown does not read it as a "
                               f"link; write each space as %20 or put the target in <...>")
    for target in relative_links(body):
        resolved = (folder / target).resolve()
        if not resolved.exists():
            report.warn(node.path, f"link to '{target}' does not exist")
            continue
        if not resolved.is_relative_to(root):
            report.warn(node.path, f"link to '{target}' leads outside the course repo; copy what it points at into "
                                   f"{MEDIA_DIR}/ (a library figure with `course refs use`) and link to that")
            continue
        if resolved.is_dir() and (resolved / HOME_FILE).is_file():
            resolved = resolved / HOME_FILE
        if resolved.suffix.lower() == ".md" and resolved.is_file():
            node.links.append(resolved.relative_to(root).as_posix())


def scan(root: Path, course: Course) -> tuple[list[Node], Report]:
    """Read every text file, by path. Problems go in the report; the files are still returned."""
    root = root.resolve()
    report = Report(root=root)
    folder = root / TEXT_DIR
    nodes: list[Node] = []
    for path in sorted(folder.rglob("*.md")) if folder.is_dir() else []:
        if any(part.startswith(".") for part in path.relative_to(folder).parts):
            continue
        rel = path.relative_to(root).as_posix()
        node = Node(id=text_id(rel), title=text_id(rel), type="", path=rel)
        _fill(node, root, course, report)
        if is_draft(rel):
            report.drafts.append(rel)  # checked like any file, but not part of the course
            continue
        nodes.append(node)
        report.items += 1
    return nodes, report


def top_node(root: Path, name: str, report: Report) -> Node | None:
    """index.md, context.md or style.md as a node, with its links checked; None if it is missing."""
    path = root / name
    if not path.is_file():
        return None
    try:
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        report.error(name, str(exc))
        return None
    stated = meta.get("title") if isinstance(meta.get("title"), str) else None
    node = Node(id=name.removesuffix(".md"), title=first_h1(body) or stated or name,
                type=str(meta.get("type") or "page"), path=name, meta=meta)
    # The homepage's outline links to every file it lists; that is checked as the outline, and only the
    # homepage's own text counts as linking to something.
    collect_links(node, _without_contents(body) if name == HOME_FILE else body, root, report)
    return node


def _without_contents(body: str) -> str:
    """The homepage's text without its "## Contents" section."""
    rows = body.splitlines()
    start = next((i for i, row in enumerate(rows) if row.strip() == "## Contents"), None)
    if start is None:
        return body
    end = next((i for i in range(start + 1, len(rows)) if rows[i].startswith("## ")), len(rows))
    return "\n".join(rows[:start] + rows[end:])


def own_titles(units: list[Unit]) -> list[Unit]:
    """The outline with each whole file shown by its own title, its first heading: a course's file is retitled by
    changing its heading, so the outline keeps no other name for it. Parts of a file keep theirs."""
    for unit in units:
        for entry in walk_entries(unit.entries):
            if entry.page is None:
                entry.title = None
    return units


def read_contents(root: Path) -> tuple[list[Unit], list[str]] | None:
    """The outline index.md lists, as (units, files listed as not placed); None if it has no "## Contents"."""
    path = root / HOME_FILE
    if not path.is_file():
        return None
    found = read_outline(path.read_text(encoding="utf-8"), TEXT_DIR)
    return (own_titles(found[0]), found[1]) if found else None


def listed_files(units: list[Unit]) -> list[str]:
    """Every file the outline lists, once each, in order."""
    return list(dict.fromkeys(entry.file for unit in units for entry in walk_entries(unit.entries)))


def in_order(nodes: list[Node], units: list[Unit]) -> list[Node]:
    """The files in the order the outline lists them, then the ones it does not list."""
    by_file = {node.file: node for node in nodes}
    order = [file for file in listed_files(units) if file in by_file]
    return [by_file[file] for file in order] + [node for node in nodes if node.file not in order]


def validate(root: Path) -> Report:
    """Check course.yaml against the schema, then the files against what course.yaml declares."""
    root = root.resolve()
    try:
        course = load_course(root)
    except yaml.YAMLError as exc:
        return Report(root=root, errors=[Problem(MANIFEST, f"invalid YAML: {exc}")])
    except ValidationError as exc:
        report = Report(root=root)
        for err in exc.errors():
            where = ".".join(str(part) for part in err["loc"]) or "(top level)"
            report.error(MANIFEST, f"{where}: {err['msg']}")
        return report

    nodes, report = scan(root, course)
    from course_copilot.kits import KitError, read_calendar  # imported here because kits builds on this module

    for node in nodes:
        if node.type == "calendar":
            try:
                read_calendar(root / node.path)
            except KitError as exc:
                report.error(node.path, str(exc).split(": ", 1)[-1])

    kinds = assessment.declared_kinds(course.details)
    files = {node.file for node in nodes}
    for node in nodes:
        for problem in assessment.problems(node.meta.get(ASSESSMENT), kinds, files):
            report.warn(node.path, f"assessment: {problem}")

    for name in TOP_FILES:
        if (root / name).is_file():
            top_node(root, name, report)
        else:
            report.warn(name, "missing; every course has one, read before anything else (see AGENTS.md)")

    home = top_node(root, HOME_FILE, report)
    if home is None:
        report.warn(HOME_FILE, "the course has no homepage; run `course homepage` to create it")
        return report
    shown = home.meta.get("title") if isinstance(home.meta.get("title"), str) else home.title
    if shown and not same_words(shown, course.title):
        report.warn(HOME_FILE, f"the title is '{shown.strip()}' but {MANIFEST} says '{course.title}'; make them agree")
    found = read_contents(root)
    if found is None:
        if nodes:
            report.warn(HOME_FILE, "it has no \"## Contents\" outline; run `course homepage` to add one")
        return report
    units, unplaced = found
    listed = set(listed_files(units))
    for file in sorted(listed - files):
        if is_draft(file):
            report.warn(HOME_FILE, f"the outline lists the draft {TEXT_DIR}/{file}; a draft is not part of the course "
                                   f"until `course draft accept` puts it in place")
        else:
            report.warn(HOME_FILE, f"the outline lists {TEXT_DIR}/{file}, which does not exist")
    drafts = set(report.drafts)
    for node in nodes:
        for target in node.links:
            if target in drafts:
                report.warn(node.path, f"links to the draft {target}, which is not part of the course; link to the "
                                       f"file it is a draft of, or accept the draft first")
    for node in nodes:
        if node.file in listed:
            continue
        if node.file in unplaced:
            report.warn(node.path, f"listed under \"{NOT_PLACED}\"; put it in a unit with `course organize`")
        else:
            report.warn(node.path, "not in the outline; run `course homepage` to list it, then place it with "
                                   "`course organize`")
    return report
