"""Command line entry point. Every command prints JSON on stdout so agents can parse it."""

import json
import re
import sqlite3
import sys
import traceback
from collections.abc import Callable
from pathlib import Path

import click
import yaml
from pydantic import ValidationError

from course_copilot import frontmatter, homepage
from course_copilot.content import add_item, link_map, organize, outline, place_course_wide
from course_copilot.errors import CourseCopilotError
from course_copilot.model import Course
from course_copilot.refs import BASES, KINDS, default_library_dir
from course_copilot.scaffold import DEFAULT_PRESET, init_course, presets
from course_copilot.workspace import (
    CONTEXT_FILE, HOME_FILE, MANIFEST, STYLE_FILE, TEXT_DIR, Problem, find_root, load_course, validate,
)


def emit(payload: dict, exit_code: int = 0) -> None:
    click.echo(json.dumps(payload, indent=2, ensure_ascii=False, default=str))  # a date as 2027-01-19
    sys.exit(exit_code)


def fail(message: str) -> None:
    emit({"ok": False, "error": message}, 1)


NOT_A_COURSE = (f"no {MANIFEST} found in {{path}} or any parent folder, so this is not a course repo. "
                "Change into one, or make this folder a course with `course init --title \"<title>\"`.")

path_option = click.option("--path", type=click.Path(exists=True, path_type=Path), default=".",
                           help="Any path inside the course repo. Defaults to the current folder.")


def open_course(path: Path) -> tuple[Path, Course]:
    """Find the course repo around `path` and load its settings, or exit with a JSON error."""
    root = find_root(path if path.is_dir() else path.parent)
    if root is None:
        fail(NOT_A_COURSE.format(path=path.resolve()))
    try:
        return root, load_course(root)
    except (yaml.YAMLError, ValidationError):
        fail(f"{MANIFEST} is not valid; run `course validate` for details")


class JsonGroup(click.Group):
    """A command group whose usage errors are JSON too, so an agent never has to parse two formats."""

    def main(self, *args, **kwargs):
        kwargs.pop("standalone_mode", None)
        for stream in (sys.stdout, sys.stderr):
            # Titles and text can be in any language; Windows would otherwise fail to print what its code page lacks.
            try:
                stream.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError, OSError):
                pass
        try:
            return super().main(*args, standalone_mode=False, **kwargs)
        except click.exceptions.Abort:
            emit({"ok": False, "error": "interrupted"}, 130)
        except click.ClickException as exc:
            payload = {"ok": False, "error": exc.format_message()}
            if isinstance(exc, click.UsageError) and exc.ctx is not None:
                payload["usage"] = " ".join(exc.ctx.get_usage().split()).removeprefix("Usage: ")
                payload["help"] = f"run `{exc.ctx.command_path} --help` for the options"
            emit(payload, 2)
        except (CourseCopilotError, sqlite3.Error) as exc:
            # What a user can act on, whichever command it came from. A damaged or locked
            # search index counts: `course refs reindex` or a retry fixes it.
            emit({"ok": False, "error": str(exc)}, 1)
        except Exception as exc:  # a bug: still JSON on stdout, with the traceback on stderr for whoever fixes it
            traceback.print_exc(file=sys.stderr)
            emit({"ok": False, "error": f"unexpected {type(exc).__name__}: {exc}", "bug": True,
                  "help": "this is a fault in course-copilot, not in the course; the traceback is on stderr"}, 1)


@click.group(cls=JsonGroup, name="course")
@click.version_option(package_name="course-copilot")
def main() -> None:
    """Course Copilot: build courses with coding agents, one repo per course."""


@main.command()
@click.argument("path", type=click.Path(file_okay=False, path_type=Path), default=".")
@click.option("--title", required=True, help="Course title.")
@click.option("--preset", type=click.Choice(presets()), default=DEFAULT_PRESET, show_default=True,
              help="Starting types, style and course-wide documents. All of it can be changed afterwards.")
@click.option("--no-git", is_flag=True, help="Do not run `git init` in the new course.")
@click.option("--kit", "kits", multiple=True, metavar="NAME",
              help="A kit to lay over the preset, such as an institution's documents. Repeat for more; later ones win.")
@click.option("--term", help="Copy this term's calendar from the kits to text/calendar.md, such as 2026-fall.")
def init(path: Path, title: str, preset: str, no_git: bool, kits: tuple[str, ...], term: str | None) -> None:
    """Turn PATH (default: current folder) into a course repo, under git unless it already is."""
    emit({"ok": True, **init_course(path, title, preset, git=not no_git, kits=list(kits), term=term)})


@main.command("validate")
@click.option("--strict", is_flag=True, help="Fail on warnings too, such as blank required fields and broken links.")
@path_option
def validate_cmd(strict: bool, path: Path) -> None:
    """Check the course you are in against the rules it declares in course.yaml.

    Errors, which break the course's structure, always fail. Warnings, which are gaps still
    to fill in, fail only with --strict.
    """
    root = find_root(path if path.is_dir() else path.parent)
    if root is None:
        fail(NOT_A_COURSE.format(path=path.resolve()))
    report = validate(root)
    passed = report.ok and not (strict and report.warnings)
    emit({**report.as_dict(), "ok": passed}, 0 if passed else 1)


@main.command("status")
@path_option
def status_cmd(path: Path) -> None:
    """Where the course stands: its files by type, how many are stubs or placeholders not written yet, its drafts,
    its problems counted, and which sections of context.md and style.md are still empty."""
    from course_copilot.status import status

    root = find_root(path if path.is_dir() else path.parent)
    if root is None:
        fail(NOT_A_COURSE.format(path=path.resolve()))
    emit({"ok": True, **status(root)})


@main.command()
def schema() -> None:
    """Print the JSON Schema for course.yaml."""
    emit(Course.model_json_schema())


@main.command("outline")
@click.option("--meta", is_flag=True, help="Include each file's other metadata, such as objectives.")
@path_option
def outline_cmd(meta: bool, path: Path) -> None:
    """The course's outline, as `course organize` takes it: its units in order, each with its files, the files that go
    with one under it, and when each happens; then the files in no unit, and every file in that order.

    Every `when` that names a week has the number beside it as `week`: N for "week N ...", and for a date, the
    calendar week counted from course.yaml's `details.starts`. It is derived each time, and `organize` ignores it.
    """
    root, course = open_course(path)
    emit({"ok": True, **outline(root, course, meta)})


def _read_data(stream, what: str):
    try:
        return yaml.safe_load(stream.read())
    except yaml.YAMLError as exc:
        fail(f"the {what} is not valid YAML or JSON: {exc}")


@main.command("conventions")
@click.option("--section", "heading", help="Only this section, by its heading, such as \"Kinds of file\" or \"Lab\".")
def conventions_cmd(heading: str | None) -> None:
    """The conventions every course follows: details, context.md and style.md, kinds of file and their sections,
    the outline, names, links and gaps. A course's own style.md wins where it says otherwise."""
    from course_copilot import conventions

    emit({"ok": True, "markdown": conventions.section(heading) if heading else conventions.text()})


@main.command("organize")
@click.argument("outline_file", metavar="OUTLINE", type=click.File("r", encoding="utf-8"))
@path_option
def organize_cmd(outline_file, path: Path) -> None:
    """Put the course's text files in units, in order, from OUTLINE (YAML or JSON, or - for stdin).

    \b
    units:
      - title: Week 2. Conceptual data modeling
        topics: [er model]              # what the unit teaches, short words
        items:
          - file: er-model-basics       # an id, or its path under text/
            when: week 2 Mon            # the course's own words, or a date; also optional: true, track: <name>
            topics: [entities, relationships]
          - file: assignment-2
            when: 2027-01-24
            assessment: {due: [{at: 2027-01-31}], graded: true, points: 10}   # kept in the file's metadata
            items:
              - file: assignment-2-solutions   # files that go with it
          - file: lecture-notes-2
            parts:                      # parts of one paged file, by the page each starts on
              - {title: ER basics, page: 1}

    This is the form `course outline` gives back, so the usual way to reorder, regroup or retag is to take
    that, change it and pass it here. The whole outline is checked first, and nothing is written while any
    problem is left. A file given an `assessment` has it set (null clears it); a file given none keeps
    whatever it has. Files left out are listed under "Not placed".
    """
    root, course = open_course(path)
    data = _read_data(outline_file, "outline")
    if isinstance(data, dict) and isinstance(data.get("outline"), dict):
        data = data["outline"]  # the whole of what `course outline` prints
    emit({"ok": True, **organize(root, course, data)})


@main.command()
@click.argument("type_name", metavar="[TYPE]", required=False)
@click.argument("title", metavar="[TITLE]", required=False)
@click.option("--from", "outline_file", type=click.File("r", encoding="utf-8"),
              help="Add a whole outline from a YAML or JSON file (or - for stdin) instead of one TYPE and TITLE.")
@click.option("--unit", help="The unit to put it at the end of, by its title; made if the course has none of that title.")
@click.option("--after", help="Id of the file to put it right after, in the same place in the outline.")
@click.option("--under", help="Id of the file it goes with, to list it under that one (a solution under its assignment).")
@click.option("--id", "item_id", help="Defaults to a slug of the title.")
@path_option
def add(type_name: str | None, title: str | None, outline_file, unit: str | None, after: str | None,
        under: str | None, item_id: str | None, path: Path) -> None:
    """Create a text file of TYPE and place it in the outline, or with --from many at once.

    Without --unit, --after or --under the file is listed under "Not placed", for `course organize` to place.

    \b
    --from takes an outline in the form `course organize` does, where an item with `type`
    makes a new file instead of naming one with `file`:
    units:
      - title: Week 1
        items:
          - {type: lecture, title: Why we sample, objectives: [...]}   # other keys are its metadata
          - {type: lab, source: "Week 1/lab1.docx", when: week 1 Fri}  # its text taken from a file
          - file: syllabus                                             # a file the course has
    A `source` can be markdown, slides, PDF, Word, HTML, text or captions, and its title is used
    when the item gives none; this is how an existing course comes in with one call. Units the
    course already has get the items appended. It is checked as a whole and written whole or not at all.
    """
    root, course = open_course(path)
    if outline_file is not None:
        if type_name or title or unit or after or under or item_id:
            fail("--from adds a whole outline; give nothing else with it")
        data = _read_data(outline_file, "outline")
        if isinstance(data, dict) and isinstance(data.get("outline"), dict):
            data = data["outline"]
        from course_copilot.adopt import import_outline

        result = import_outline(root, course, data)
    elif not (type_name and title):
        fail("pass a TYPE and a TITLE, or --from <file> to add a whole outline")
    else:
        result = add_item(root, course, type_name, title, unit, after, under, item_id)
        from course_copilot.conventions import sections_for

        if shape := sections_for(root, type_name):
            result["write_with"] = shape  # the sections a file of this kind has, from style.md or the conventions
    emit({"ok": True, **result})


@main.command()
@click.argument("sources", nargs=-1, required=True, metavar="SOURCE...", type=click.Path(path_type=Path))
@click.option("--type", "type_name", required=True, help="The content type each source becomes.")
@click.option("--unit", help="The unit to put them in, by its title; made if the course has none of that title. A folder "
                             "otherwise becomes a unit of its own name.")
@click.option("--after", help="Id of the file to put them right after, in order.")
@click.option("--move", is_flag=True, help="Remove the originals once they are adopted. By default they are left in place.")
@click.option("--title", help="With --origin: the title, if the content does not start with a heading.")
@click.option("--origin", help="For content written out from a source: the URL it came from.")
@click.option("--recording", help="For one caption file (.srt, .vtt): the URL of the video or audio it transcribes.")
@path_option
def adopt(sources: tuple[Path, ...], type_name: str, unit: str | None, after: str | None, move: bool,
          title: str | None, origin: str | None, recording: str | None, path: Path) -> None:
    """Bring existing material into the course as content, in the order given.

    Each SOURCE is a file, which becomes one text file, or a folder, which becomes a unit of
    the outline holding what is in it in name order. Markdown keeps its text and any metadata
    it has. Slides, PDFs, Word documents, web pages and plain text are converted to markdown;
    the original is kept under raw/ and its pictures under media/. Links between the sources
    are rewritten, and a folder's other files go under media/. A caption file (.srt, .vtt)
    becomes a timed transcript; give --recording to link each section to its moment.

    For anything else, whoever could read it writes it out as markdown, and that comes in
    with --origin to record the URL it came from: as `-` for
    standard input, or as one markdown file.
    """
    from course_copilot.adopt import adopt as adopt_material

    root, course = open_course(path)
    result = adopt_material(root, course, list(sources), type_name, unit, move, title, origin, recording, after)
    emit({"ok": True, **result})


@main.command()
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--to", "out", type=click.Path(dir_okay=False, path_type=Path),
              help="Write the markdown to this file and report only where it went.")
@click.option("--pdf", "pdf", type=click.Path(dir_okay=False, path_type=Path),
              help="Render a slide deck or Word file to this PDF, to look at its pages. Needs LibreOffice.")
def convert(file: Path, out: Path | None, pdf: Path | None) -> None:
    """Read FILE (slides, PDF, Word, HTML, EPUB or text) as markdown, without adding it anywhere.

    For material that informs the course but is not a content file, such as an old
    syllabus to rewrite or a document to learn a format from. With --pdf, a deck or
    Word file is rendered instead, for looking at how its pages are laid out.
    """
    from course_copilot.refs.parse import parse_file

    if pdf is not None:
        from course_copilot.refs.render import RENDERED_SUFFIXES, render

        if file.suffix.lower() not in RENDERED_SUFFIXES:
            fail(f"{file.name}: only slide decks and Word files ({', '.join(RENDERED_SUFFIXES)}) are rendered to PDF")
        outcome = render([file.resolve()])[file.resolve()]
        if not isinstance(outcome, bytes):
            fail(f"{file.name}: {outcome}")
        pdf.parent.mkdir(parents=True, exist_ok=True)
        pdf.write_bytes(outcome)
        emit({"ok": True, "file": str(file), "pdf": str(pdf)})

    parsed = parse_file(file, file.name)
    texts = [doc for doc in parsed.documents if doc.content == "extracted"]
    markdown = "\n\n".join(doc.markdown.strip() for doc in texts)
    result = {"ok": True, "file": str(file), "title": parsed.title or (texts[0].title if texts else None),
              "characters": len(markdown), "pictures": len(parsed.media)}
    if out is None:
        result["markdown"] = markdown
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown + "\n", encoding="utf-8", newline="\n")
        result["written_to"] = str(out)
    emit(result)


@main.command()
@click.argument("item", required=False)
@click.option("--ref", help="List the files that use this reference from the reference library.")
@path_option
def links(item: str | None, ref: str | None, path: Path) -> None:
    """Show what each file links to and what links back to it. ITEM is an id or a path."""
    root, course = open_course(path)
    entries = link_map(root, course)
    if ref:
        used_by = [{key: entry[key] for key in ("id", "title", "path")} for entry in entries if ref in entry["references"]]
        emit({"ok": True, "ref": ref, "used_by": used_by})
    if item:
        match = next((entry for entry in entries if item in (entry["id"], entry["path"])), None)
        if match is None:
            fail(f"nothing in this course has the id or path '{item}'; `course outline` lists what there is")
        emit({"ok": True, **match})
    emit({"ok": True, "files": entries})


@main.command("homepage")
@path_option
def homepage_cmd(path: Path) -> None:
    """Create index.md, the course homepage, or bring its outline up to date: new files listed under "Not placed",
    files that are gone dropped."""
    root, course = open_course(path)
    emit({"ok": True, **homepage.refresh(root, course)})


@main.group()
def kit() -> None:
    """Kits: files and term calendars that courses start from, such as an institution's."""


def _kit_call(action: Callable) -> None:
    emit({"ok": True, **action()})


@kit.command("list")
def kit_list() -> None:
    """List the kits on this machine: your own, and those from installed plugins."""
    from course_copilot.kits import available, own_kits_dir

    def listed() -> dict:
        found = available()
        result = {"own_kits": str(own_kits_dir()), "kits": [kit.as_dict() for kit in found["kits"].values()]}
        if found["hidden"]:
            result["hidden"] = found["hidden"]  # own kits hiding a plugin's kit of the same name
        if found["problems"]:
            result["unreadable"] = found["problems"]
        return result

    _kit_call(listed)


@kit.command("show")
@click.argument("name")
def kit_show(name: str) -> None:
    """Show one kit: what it holds and the terms it has calendars for."""
    from course_copilot.kits import find_kit

    _kit_call(lambda: find_kit(name).as_dict())


@kit.command("apply")
@click.argument("names", nargs=-1, required=True, metavar="NAME...")
@click.option("--term", help="Also copy this term's calendar to text/calendar.md.")
@click.option("--replace", is_flag=True, help="Overwrite files the course already has with the kit's.")
@path_option
def kit_apply(names: tuple[str, ...], term: str | None, replace: bool, path: Path) -> None:
    """Copy kits into the course you are in, in order. Files the course already has are kept unless --replace."""
    from course_copilot.kits import apply_kits, check_course

    root, course = open_course(path)

    def applied() -> dict:
        result = apply_kits(root, list(names), course.title, term, replace=replace)
        check_course(root, result["written"])
        placed = place_course_wide(root, load_course(root), [rel for rel in result["written"]
                                                             if rel.startswith(f"{TEXT_DIR}/")])
        if placed:
            result["placed"] = placed  # under the outline's "Course-wide" unit
        return result

    _kit_call(applied)


@kit.command("status")
@path_option
def kit_status(path: Path) -> None:
    """For each file a kit gave this course: current, edited here, changed in the kit, or both."""
    from course_copilot.kits import status

    root, _ = open_course(path)
    _kit_call(lambda: status(root))


@kit.command("update")
@path_option
def kit_update(path: Path) -> None:
    """Take the kits' new versions of the files this course has not edited; list those changed on both sides."""
    from course_copilot.kits import update

    root, _ = open_course(path)
    _kit_call(lambda: update(root))


@kit.command("save")
@click.argument("name")
@click.option("--title", required=True, help="What the kit is, such as \"Statistics department, fall format\".")
@click.option("--description", default="", help="When to use it.")
@click.option("--include", multiple=True, metavar="PATH",
              help="A file or folder of the course to save. Repeat for more. Defaults to course.yaml, AGENTS.md, "
                   "style.md and the text files of type document.")
@click.option("--to", "to", type=click.Path(file_okay=False, path_type=Path),
              help="Save into the kits/ folder of this checkout, to publish it as a plugin, instead of your own kits.")
@click.option("--replace", is_flag=True, help="Overwrite a kit of the same name.")
@path_option
def kit_save(name: str, title: str, description: str, include: tuple[str, ...], to: Path | None, replace: bool,
             path: Path) -> None:
    """Save the format and documents of the course you are in as a kit named NAME, for other courses to start from.

    Content is never saved. The course title is replaced by a placeholder, and the term in
    text/calendar.md, if any, becomes one of the kit's calendars.
    """
    from course_copilot.kits import save_kit

    root, _ = open_course(path)
    _kit_call(lambda: save_kit(root, name, title, description, to, list(include) or None, replace))


@main.command("calendar")
@path_option
def calendar_cmd(path: Path) -> None:
    """The course's term week by week, from text/calendar.md: the date of every meeting, and the days without classes."""
    from course_copilot.kits import calendar

    root, _ = open_course(path)
    _kit_call(lambda: calendar(root))


@main.group()
def draft() -> None:
    """Drafts: work in progress kept out of the course until it is accepted.

    A draft is text/<id>.draft.md beside text/<id>.md. Nothing in the course lists it or links to it.
    Write new content and revisions in a draft, then accept it to put it in place.
    """


@draft.command("list")
@path_option
def draft_list(path: Path) -> None:
    """Every draft, the file it is a draft of, and whether the course has that file yet."""
    from course_copilot.drafts import drafts

    root, course = open_course(path)
    emit({"ok": True, "drafts": drafts(root, course)})


@draft.command("start")
@click.argument("item", metavar="ID")
@path_option
def draft_start(item: str, path: Path) -> None:
    """Begin a draft of a file the course has, by copying its text to text/<ID>.draft.md."""
    from course_copilot.drafts import start

    root, course = open_course(path)
    emit({"ok": True, **start(root, course, item)})


@draft.command("diff")
@click.argument("item", metavar="ID")
@path_option
def draft_diff(item: str, path: Path) -> None:
    """How the draft of ID differs from the file, as a unified diff, to show before accepting it."""
    from course_copilot.drafts import diff

    root, course = open_course(path)
    emit({"ok": True, **diff(root, course, item)})


@draft.command("accept")
@click.argument("item", metavar="ID")
@click.option("--unit", help="For a draft of a file the course does not have yet: the unit to put it at the end of.")
@click.option("--after", help="For a new file: the id of the file to put it right after.")
@click.option("--under", help="For a new file: the id of the file to list it under.")
@path_option
def draft_accept(item: str, unit: str | None, after: str | None, under: str | None, path: Path) -> None:
    """Put the draft of ID into the course: its text replaces the file's, or becomes a new file placed in the
    outline. A draft with errors is refused; blanks it still has are reported by `course validate` afterwards."""
    from course_copilot.drafts import accept

    root, course = open_course(path)
    emit({"ok": True, **accept(root, course, item, unit, after, under)})


@main.group()
def hook() -> None:
    """Entry points for agent hooks. Not meant to be run by hand."""


def _listed(heading: str, problems: list[Problem], limit: int = 10) -> list[str]:
    lines = [heading] + [f"- {problem}" for problem in problems[:limit]]
    if len(problems) > limit:
        lines.append(f"...and {len(problems) - limit} more; `course validate` lists them all.")
    return lines


@hook.command("post-edit")
def hook_post_edit() -> None:
    """After an agent edits a file: keep the homepage current and check what was edited.

    Reads the hook event as JSON on stdin. Acts only when the edited file is course.yaml,
    the homepage, context.md, style.md, or under text/ of a course repo. Errors in the edited file,
    which break the course's structure, exit 2 and go back to the agent to fix now. Warnings
    in it, such as a blank required field or a link to a file not written yet, are passed to
    the agent as context and do not interrupt it: half-written work is normal while drafting.
    Problems elsewhere in the course are counted, not listed, so an edit is never blamed for
    another file. An edit to course.yaml can invalidate any file, so for it every problem counts.
    """
    try:
        event = json.loads(frontmatter.read_stdin())
    except ValueError:
        return
    file_path = (event.get("tool_input") or {}).get("file_path") if isinstance(event, dict) else None
    if not file_path:
        return
    path = Path(file_path).resolve()
    root = find_root(path.parent)
    if root is None:
        return
    rel = path.relative_to(root).as_posix()
    if rel not in (MANIFEST, HOME_FILE, CONTEXT_FILE, STYLE_FILE) and rel.split("/")[0] != TEXT_DIR:
        return
    try:
        homepage.refresh(root, load_course(root))
    except (yaml.YAMLError, ValidationError):
        pass  # validate below reports what is wrong with course.yaml
    report = validate(root)
    errors = report.errors
    if rel == MANIFEST:
        mine = [error for error in errors if error.path == MANIFEST]
        warnings = report.warnings
        if not mine and errors:
            # The settings are valid, but files no longer fit them: likely this edit's doing.
            click.echo("\n".join(_listed(
                f"{MANIFEST} is valid, but {len(errors)} problem(s) remain in the course's files under these settings:",
                errors)), err=True)
            sys.exit(2)
    else:
        mine = [error for error in errors if error.concerns(rel)]
        warnings = [warning for warning in report.warnings if warning.concerns(rel)]
    if mine:
        lines = [f"course validate found problems with {rel}:"]
        lines += [f"- {error}" for error in mine]
        if others := len(errors) - len(mine):
            lines.append(f"({others} other problem(s) elsewhere in the course are not from this file; "
                         f"`course validate` lists them.)")
        click.echo("\n".join(lines), err=True)
        sys.exit(2)
    if warnings:
        heading = (f"Under these settings the course has {len(warnings)} gap(s) still to fill in; nothing is broken:"
                   if rel == MANIFEST else f"Still to fill in for {rel}; nothing is broken, so finish when ready:")
        click.echo(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse", "additionalContext": "\n".join(_listed(heading, warnings))}}))


def _event() -> dict:
    try:
        event = json.loads(frontmatter.read_stdin())
    except ValueError:
        return {}
    return event if isinstance(event, dict) else {}


@hook.command("session-start")
def hook_session_start() -> None:
    """When a session opens: tell the agent whether it is in a course, and where the course stands.

    Reads the hook event as JSON on stdin. Outside a course it says nothing, so the plugin costs other
    projects nothing. It also marks the start, for the end-of-turn check.
    """
    from course_copilot.status import describe, mark, status

    event = _event()
    if session := str(event.get("session_id") or ""):
        mark(session)
    root = find_root(Path(event.get("cwd") or ".").resolve())
    if root is None:
        return
    click.echo(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart", "additionalContext": describe(status(root))}}))


@hook.command("stop")
def hook_stop() -> None:
    """When the agent finishes a turn: check the course files the turn changed, however they were changed.

    The edit hook sees only the editing tools; files written by `course` commands, scripts or the shell
    are checked here. Only files changed since the last turn ended are looked at, so a turn is never
    blamed for problems it did not make (an edit to course.yaml can break any file, so then every error
    counts). Errors exit 2 and go back to the agent; it is asked once, never in a loop. Gaps are left to
    `course validate`. The homepage is refreshed first, so its outline lists files added by other means.
    """
    from course_copilot.status import changed_since_mark, mark

    event = _event()
    session = str(event.get("session_id") or "")
    root = find_root(Path(event.get("cwd") or ".").resolve())
    if not session or root is None:
        return
    changed = changed_since_mark(root, session)
    if not changed or event.get("stop_hook_active"):
        mark(session)
        return
    try:
        homepage.refresh(root, load_course(root))
    except (yaml.YAMLError, ValidationError):
        pass  # validate below reports what is wrong with course.yaml
    errors = validate(root).errors
    mine = errors if MANIFEST in changed else [e for e in errors if any(e.concerns(rel) for rel in changed)]
    mark(session)
    if mine:
        click.echo("\n".join(_listed(
            f"Files changed this turn break the course; fix these before finishing ({len(changed)} file(s) changed):",
            mine)), err=True)
        sys.exit(2)


@main.group()
@click.option("--library", type=click.Path(file_okay=False, path_type=Path), envvar="COURSE_REFS_DIR",
              help="Library folder. Defaults to $COURSE_REFS_DIR, then ~/.course-copilot/refs.")
@click.pass_context
def refs(ctx: click.Context, library: Path | None) -> None:
    """Search and manage the shared reference library of courses, books and web pages."""
    ctx.obj = library or default_library_dir()


def _mapping(item: str, value: str) -> dict:
    """`{a: 1, b: [x, y]}` as a mapping: each value kept as written, a whole number as a number, a list as a list."""
    try:
        parsed = yaml.load(value, Loader=yaml.BaseLoader)  # every scalar as its text, so 18.10 stays 18.10
    except yaml.YAMLError:
        parsed = None
    if not isinstance(parsed, dict) or not parsed:
        fail(f"'{item}': a mapping is written {{key: value, ...}}")

    def scalar(text: str) -> object:
        if not isinstance(text, str) or not text.strip():
            fail(f"'{item}': each key of a mapping has a value, a word or a [list] of them")
        return int(text) if re.fullmatch(r"-?\d+", text.strip()) else text.strip()

    found: dict = {}
    for key, sub in parsed.items():
        if not isinstance(key, str) or not key.strip():
            fail(f"'{item}': a mapping's keys are words")
        found[key.strip()] = [scalar(each) for each in sub] if isinstance(sub, list) else scalar(sub)
    return found


def _pairs(values: tuple[str, ...], clear: bool = False) -> dict:
    """FIELD=VALUE pairs from the command line. A value is kept as written, so a code like 18.10 stays
    18.10, except that [a, b] is a list and {a: 1, b: 2} a mapping."""
    pairs = {}
    for item in values:
        key, sep, value = item.partition("=")
        if not sep or not key.strip():
            fail(f"'{item}' is not FIELD=VALUE")
        value = value.strip()
        if not value:
            if not clear:
                fail(f"'{item}' has no value")
            pairs[key.strip()] = None
            continue
        if value.startswith("{") and value.endswith("}"):
            pairs[key.strip()] = _mapping(item, value)
            continue
        parsed = None
        if value.startswith("[") and value.endswith("]"):
            try:
                parsed = yaml.safe_load(value)
            except yaml.YAMLError:
                parsed = None
        pairs[key.strip()] = [str(item) for item in parsed] if isinstance(parsed, list) else value
    return pairs


def _details(values: tuple[str, ...]) -> dict:
    from course_copilot.refs.ingest import check_details

    return check_details(_pairs(values))


def _where(values: tuple[str, ...]) -> dict:
    """FIELD=VALUE filters, each value as written. FIELD.KEY=VALUE reads one key of a mapping detail."""
    found = {}
    for item in values:
        key, sep, value = item.partition("=")
        if not sep or not key.strip() or not value.strip():
            fail(f"'{item}' is not FIELD=VALUE")
        found[key.strip().casefold()] = value.strip()
    return found


def _with_library(root: Path, action: Callable) -> None:
    # Imported here so commands that never touch the library stay fast.
    from course_copilot.refs.store import Library

    with Library(root) as library:
        result = action(library)
    emit({"ok": True, **result})


@refs.command("add")
@click.argument("sources", nargs=-1, required=True, metavar="SOURCE...")
@click.option("--kind", type=click.Choice(KINDS), help="What the source is. Required for a new reference.")
@click.option("--title", help="Defaults to the title found in the source, then its file or site name.")
@click.option("--author")
@click.option("--id", "ref_id", help="Defaults to a slug of the title.")
@click.option("--into", help="Add to this existing reference, for example further pages of the same course site.")
@click.option("--origin", help="For text written out from a source: the URL it came from.")
@click.option("--no-render", is_flag=True,
              help="Do not make PDFs of slide decks and Word files. Faster, but their pages cannot then be looked at.")
@click.option("--replace", is_flag=True,
              help="Overwrite an existing reference with the same id; with --into, overwrite files of the same name.")
@click.option("--meta", "meta", multiple=True, metavar="FIELD=VALUE",
              help="A detail about the source that searches can filter on, such as institution=MIT or level=undergraduate. "
                   "Repeat for more; a value like [a, b] is a list.")
@click.option("--part-of", help="The reference this one belongs to, such as the course that uses a paper. Not for a book, which "
              "stands by itself so that every course can link it.")
@click.option("--role", help="What these files are within the source, such as syllabus, lecture or assignment.")
@click.option("--source-url", "source_urls", multiple=True, metavar="SOURCE=URL",
              help="A local file's original address, such as the Google Doc it was exported from. Repeat for more.")
@click.pass_obj
def refs_add(root: Path, sources: tuple[str, ...], kind: str | None, title: str | None, author: str | None,
             ref_id: str | None, into: str | None, origin: str | None, no_render: bool,
             replace: bool, meta: tuple[str, ...], part_of: str | None,
             role: str | None, source_urls: tuple[str, ...]) -> None:
    """Add each SOURCE (a file, a folder, or the URL of a web page or file) to the library.

    All the sources given become one reference. Videos and audio are not stored: use `course refs link`.

    For a source this tool cannot read, whoever could read it writes its text out as markdown,
    and that comes in with --origin to record where it came from: as `-` for
    standard input, or as one markdown or text file.

    Where LibreOffice is installed, each slide deck and Word file is also rendered to a PDF
    kept beside it, so search results can point at the page as it looks.
    """
    from course_copilot.refs.ingest import add_reference
    from course_copilot.refs.transcript import is_media

    if into and (kind or author or ref_id or meta or part_of or (title and not origin)):
        fail("--into adds to an existing reference, so --kind, --title, --author, --id, --meta and "
             "--part-of do not apply; change those with `course refs meta`")
    if not into and not kind:
        fail(f"--kind is required for a new reference (one of {', '.join(KINDS)})")
    if kind in ("video", "audio") and any(source.startswith(("http://", "https://")) for source in sources):
        fail("a video or audio URL is not downloaded; add it with `course refs link <url> --kind "
             f'{kind} --title "<title>"`, which keeps notes and a transcript in place of the recording')
    _with_library(root, lambda library: add_reference(
        library, list(sources), kind=kind, title=title, author=author, ref_id=ref_id, replace=replace, into=into,
        origin=origin, render_pages=not no_render, details=_details(meta),
        part_of=part_of, role=role.strip().lower() if role else None,
        urls=dict(pair.split("=", 1) for pair in source_urls if "=" in pair)))


@refs.command("link")
@click.argument("url")
@click.option("--kind", type=click.Choice(KINDS), required=True, help="What the source is.")
@click.option("--title", required=True, help="Nothing is fetched, so the title must be given.")
@click.option("--author")
@click.option("--id", "ref_id", help="Defaults to a slug of the title.")
@click.option("--based-on", type=click.Choice(BASES), help="What the notes are written from.")
@click.option("--notes", type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path),
              help="Markdown notes to use (a file, or - for stdin), instead of an empty outline to fill in.")
@click.option("--transcript", type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path),
              help="A transcript or caption file (text, SRT or WebVTT; - for stdin) to keep alongside the notes.")
@click.option("--replace", is_flag=True, help="Overwrite an existing reference with the same id.")
@click.option("--meta", "meta", multiple=True, metavar="FIELD=VALUE", help="A detail about the source, as for `refs add`.")
@click.option("--part-of", help="The reference this one belongs to, such as the course that uses a paper. Not for a book, which "
              "stands by itself so that every course can link it.")
@click.pass_obj
def refs_link(root: Path, url: str, kind: str, title: str, author: str | None, ref_id: str | None,
              based_on: str | None, notes: Path | None, transcript: Path | None, replace: bool,
              meta: tuple[str, ...], part_of: str | None) -> None:
    """Add a source hosted at URL, such as a video, without storing it: only text about it is kept."""
    from course_copilot.refs.ingest import link_reference

    _with_library(root, lambda library: link_reference(
        library, url, kind=kind, title=title, author=author, ref_id=ref_id, based_on=based_on,
        notes=notes, transcript=transcript, replace=replace, details=_details(meta),
        part_of=part_of))


@refs.command("notes")
@click.argument("ref")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path))
@click.option("--based-on", type=click.Choice(BASES), required=True, help="What the notes are written from.")
@click.pass_obj
def refs_notes(root: Path, ref: str, file: Path, based_on: str) -> None:
    """Add or replace REF's context from FILE (markdown, or - for stdin): context.md, beside index.md.

    The context says what the reference is and how its parts fit together: for a course, its
    profile; for a book, an overview and table of contents. It is searchable at once and listed
    first; it links the reference's files from its top, [HW3](text/hw3.md).
    """
    from course_copilot.refs.ingest import add_notes

    _with_library(root, lambda library: add_notes(library, ref, file, based_on))


@refs.command("style")
@click.argument("ref")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path))
@click.option("--based-on", type=click.Choice(BASES), required=True, help="What it is written from.")
@click.option("--title", help="Defaults to the title it has, else \"Teaching style: <the reference's title>\".")
@click.pass_obj
def refs_style(root: Path, ref: str, file: Path, based_on: str, title: str | None) -> None:
    """Add or replace REF's teaching style from FILE (markdown, or - for stdin): style.md, beside context.md.

    How the course is taught: its lectures, devices, slides, assignments, sections and voice, each
    point linked to pages that show it. Like the context it is searchable at once (role style,
    `--role style`), listed in index.md, kept when sources are added again, and links the
    reference's files from its top, [HW3](text/hw3.md). `course refs show` says whether a
    reference has one (`style`).
    """
    from course_copilot.refs.ingest import add_style

    _with_library(root, lambda library: add_style(library, ref, file, based_on, title))


@refs.command("write")
@click.argument("ref")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path))
@click.option("--name", required=True, help="The text file to write, such as missing-old-exams.md.")
@click.option("--title", required=True)
@click.option("--based-on", type=click.Choice(BASES), required=True, help="What the text is written from.")
@click.option("--role", help="Its role, such as missing.")
@click.option("--url", help="Where what it describes is, if anywhere.")
@click.option("--meta", "meta", multiple=True, metavar="FIELD=VALUE", help="Anything else to record, such as access=sign-in.")
@click.pass_obj
def refs_write(root: Path, ref: str, file: Path, name: str, title: str, based_on: str, role: str | None,
               url: str | None, meta: tuple[str, ...]) -> None:
    """Add or replace a text file of our own writing in REF, from FILE (markdown, or - for stdin).

    For what is not the source's own words but belongs among its files, such as a record of
    material the source links but the library cannot hold. It is labelled as described.
    """
    from course_copilot.refs.ingest import write_text

    _with_library(root, lambda library: write_text(
        library, ref, file, name=name, title=title, based_on=based_on, role=role.strip().lower() if role else None,
        url=url, details=_details(meta)))


@refs.command("rename")
@click.argument("ref")
@click.argument("file")
@click.argument("name", required=False)
@click.option("--title", help="A new title for the file.")
@click.pass_obj
def refs_rename(root: Path, ref: str, file: str, name: str | None, title: str | None) -> None:
    """Give FILE, a text file of REF, a new NAME in its folder (and with --title a new title), and point every link
    to it at the new name: in REF's files, its index.md, the links on its pages, and ref: links from other references.

    For a file whose name or title does not say what it is: `dont-panic-2.md` that is Problem Set 6's Python
    version, a page titled after its site.
    """
    _with_library(root, lambda library: library.rename_file(ref, file, name or Path(file).name, title))


@refs.command("drop")
@click.argument("ref")
@click.argument("file")
@click.option("--source", "from_source", is_flag=True,
              help="Take away a file made from the source, with its original and pictures; refused while linked.")
@click.pass_obj
def refs_drop(root: Path, ref: str, file: str, from_source: bool) -> None:
    """Take away FILE, a text file of our own writing in REF (one `course refs write` made).

    For a record that no longer holds, such as a missing-*.md for material the library has since
    added. A file made from the source is refused: add the source again to change it.
    """
    from course_copilot.refs.ingest import drop_text

    _with_library(root, lambda library: drop_text(library, ref, file, from_source))


@refs.command("fix")
@click.argument("ref")
@click.argument("file", required=False)
@click.argument("text", required=False, type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path))
@click.option("--page", type=click.IntRange(1), help="The page to replace, as its \"## Page N\" heading numbers it.")
@click.option("--batch", "manifest", type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path),
              help="Instead of FILE, TEXT and --page: a JSON list (or - for stdin) of "
                   "{\"file\", \"page\", \"path\"}, each a page and the markdown file holding its text.")
@click.pass_obj
def refs_fix(root: Path, ref: str, file: str | None, text: Path | None, page: int | None, manifest: Path | None) -> None:
    """Replace one page of FILE in REF with TEXT (markdown, or - for stdin): a transcription made by looking at it.

    For a page the converter got wrong: a table, an equation, code, a handwritten page. Write the
    page's own words, in order, as markdown (tables as tables, math in LaTeX); add nothing of your
    own. The page is labelled transcribed in search results, and kept when the file is added again.

    Links put around the page's words with `course refs link-text` are kept: each is put back
    around the same words in TEXT. One whose words TEXT does not have exactly once is listed
    under `links_lost`.

    For many pages, give `--batch MANIFEST` instead: they are applied in the order listed, several
    pages of one file included, and the search index is rebuilt once at the end. A page that cannot
    be applied is listed under `failed` and the others still are; the command then exits non-zero.
    """
    from course_copilot.refs.ingest import _read

    if manifest is not None:
        if file or text or page:
            fail("give either --batch MANIFEST or FILE TEXT --page N, not both")
        try:
            entries = json.loads(_read(manifest, "batch manifest"))
        except json.JSONDecodeError as exc:
            fail(f"the batch manifest is not valid JSON: {exc}")
        if not isinstance(entries, list):
            fail("the batch manifest must be a JSON list of {\"file\", \"page\", \"path\"}")
        from course_copilot.refs.store import Library

        with Library(root) as library:
            result = library.fix_pages(ref, entries)
        emit({"ok": not result["failed"], **result}, 1 if result["failed"] else 0)
    if not (file and text and page):
        fail("give FILE, TEXT and --page N, or --batch MANIFEST")
    _with_library(root, lambda library: library.fix_page(ref, file, page, _read(text, "page text")))


@refs.command("summarize")
@click.argument("ref")
@click.argument("file")
@click.argument("text", required=False, type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path))
@click.option("--remove", is_flag=True, help="Take FILE's summary away (no TEXT).")
@click.pass_obj
def refs_summarize(root: Path, ref: str, file: str, text: Path | None, remove: bool) -> None:
    """Write TEXT (markdown, or - for stdin) as the summary of FILE, a code file of REF, above its code.

    A packet of code (a zip, a starter folder, a lone script) gets one summary, above its main file:
    what the packet is for, its files, what students fill in. The text file then reads: its title,
    "## Summary" (yours, labelled described in search), and "## Code" (the source's own). Kept when
    the file is added again; summarizing again replaces it; --remove takes it away.

    For a lecture video's transcript (`course refs transcript --name`), TEXT is its outline, written
    above the timed sections as "## Outline": one bullet per part, opening with the section it starts
    in and ending with the slide pages it shows, `- [12:05](#12-05) SELECT, slides
    [pp. 25-27](<lecture0.pdf.md#page-25>)`. Each deck's slide list then shows those moments.
    """
    from course_copilot.refs.ingest import _read

    if remove == (text is not None):
        raise click.UsageError("give TEXT to write a summary, or --remove to take it away, not both")
    _with_library(root, lambda library: library.summarize(ref, file, None if remove else _read(text, "summary")))


@refs.command("link-text")
@click.argument("ref")
@click.argument("file")
@click.option("--words", required=True, help="The words to make the link, exactly as the page has them.")
@click.option("--to", "to", required=True,
              help="Where it leads: a text file of REF as `course refs show` names it, with any #section "
                   "(hw6.md, slides.pdf.md#page-54), or another reference, ref:<id>#<file>.")
@click.option("--page", type=click.IntRange(1), help="The page the words are on, for a file in pages.")
@click.option("--within", help="Longer words around them, there once, when the words alone are there more than once.")
@click.option("--remove", is_flag=True, help="Take away a link added this way.")
@click.pass_obj
def refs_link_text(root: Path, ref: str, file: str, words: str, to: str, page: int | None, within: str | None,
                   remove: bool) -> None:
    """Make words a page of FILE already has a link, where the course points at another of its parts.

    For a cross-reference the source makes in words, such as "JDBC PreparedStatements for HW6" on a
    lecture slide: `--words "for HW6" --to hw6.md`. The words must be on the page (or in the file,
    for one not in pages) exactly once and not already in a link; none of them changes, so the page
    stays the source's own words. The link is recorded in the file's header and kept when the page
    is transcribed again with `course refs fix` or the file is added again. `course refs links` then
    lists it on both sides: from FILE, and into the file it leads to.
    """
    _with_library(root, lambda library: library.link_words(ref, file, words, to, page, within, remove))


@refs.command("convert-figures")
@click.argument("ref")
@click.option("--dry-run", is_flag=True, help="Change nothing: say which pictures would be merged or shrunk, and the "
                                              "MB saved.")
@click.pass_obj
def refs_convert_figures(root: Path, ref: str, dry_run: bool) -> None:
    """Make REF's pictures PNG or JPG in place, one copy of each and none oversized, without reading its sources again.

    A PNG, JPG or animated GIF is left as it is; any other picture (JPEG 2000, a GIF of one frame,
    TIFF, BMP, WebP) becomes a PNG of the same pixels, page-03-1.jp2 becoming page-03-1.png. Every picture link in its text
    follows, keeping its alt text and any description; the figure keeps its id, so its place in
    figure search and the credits `course refs use` wrote stay right. Adding a source again does
    the same. For a shared library's checkout, `course refs check --fix` does it there.

    Pictures with the same bytes become one file, every link pointing at it, so it is described once; where
    the copies were described differently, the kept copy's description wins and the others are listed under
    `descriptions_dropped`. A picture over 1600 pixels on its longest side is shrunk to that, and a PNG of 300 KB
    or more that is an opaque photograph becomes a JPG when that at least halves it; diagrams, screenshots and
    transparent pictures stay PNG. Adding a source does this too.
    """
    _with_library(root, lambda library: library.convert_figures(ref, dry_run))


@refs.command("relink")
@click.argument("ref")
@click.pass_obj
def refs_relink(root: Path, ref: str) -> None:
    """Point REF's pages' own links at the library's copies of what they link to.

    A link to a web address that REF holds as a text file, matched by the address the file came
    from, is written to that file instead; one another reference holds becomes ref:<id>#<file>.
    Other addresses stay as they are. `course refs add` does this itself; this is for pages added
    before it did, or after the reference they link to was added.
    """
    def run(library) -> dict:
        changed = library.point_links_home(ref)
        library.index(ref)
        return {"ref": ref, "links_to_held_copies": changed}

    _with_library(root, run)


@refs.command("transcript")
@click.argument("ref")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path))
@click.option("--name", help="Hold it as a lecture video of REF: one text file of REF under this name, such as "
                             "lecture-0-video.md, with role video. Needs --url and --title.")
@click.option("--url", help="With --name: the address of the recording; each section links the moment it starts.")
@click.option("--title", help="With --name: the lecture's title, such as \"Lecture 0: Querying\".")
@click.pass_obj
def refs_transcript(root: Path, ref: str, file: Path, name: str | None, url: str | None, title: str | None) -> None:
    """Add or replace the transcript of REF from FILE (text, SRT or WebVTT; - for stdin).

    With --name, a course's lecture video: the transcript is a file of the course, in sections by start time, and
    `course refs summarize` writes its outline above them, each part linked to its section and to the slide pages
    it shows ([pp. 25-27](<lecture0.pdf.md#page-25>)); each deck's slide list then shows those moments."""
    from course_copilot.refs.ingest import add_transcript

    _with_library(root, lambda library: add_transcript(library, ref, file, name, url, title))


where_option = click.option("--where", "where", multiple=True, metavar="FIELD=VALUE",
                            help="Only references with this detail, such as level=undergraduate or part_of=<id>. "
                                 "Repeat to require several.")


uses_option = click.option("--uses", help="Only references that link to this one, such as the courses that assign a book.")
uses_as_option = click.option(
    "--uses-as", "uses_as", metavar="WORD",
    help="With --uses, only references whose link to it is on a line starting with WORD (ignoring case and any "
         "list marker), such as required for a profile's line \"- Required: [Lohr](ref:lohr-sampling)\".")


@refs.command("list")
@click.option("--kind", type=click.Choice(KINDS))
@where_option
@uses_option
@uses_as_option
@click.pass_obj
def refs_list(root: Path, kind: str | None, where: tuple[str, ...], uses: str | None, uses_as: str | None) -> None:
    """List the references in your own library and in the shared libraries found here."""
    _with_library(root, lambda library: library.list(kind, _where(where), uses, uses_as))


@refs.command("show")
@click.argument("ref")
@click.pass_obj
def refs_show(root: Path, ref: str) -> None:
    """Show one reference's metadata and its outline of sections."""
    _with_library(root, lambda library: library.show(ref))


@refs.command("links")
@click.argument("ref")
@click.argument("file", required=False)
@click.pass_obj
def refs_links(root: Path, ref: str, file: str | None) -> None:
    """What REF, or one FILE of it (as `course refs show` names it), links to and is linked from.

    Links are written in notes: to another reference by id, [Lohr, ch. 2](ref:lohr-sampling), to one of
    its files or sections after a '#', (ref:lohr-sampling#book.pdf.md/page-42), and to the reference's
    own files by their path, [HW3](hw3.md). Links in the source's own pages count too: from a page to
    another of its files, [for HW6](hw6.md) or [joins](<lec03_joins.pdf.md#page-54>), as `course refs
    link-text` and `course refs relink` write them. Each comes with where it lands, or why it lands nowhere.
    """
    _with_library(root, lambda library: library.links(ref, file))


@refs.command("search")
@click.argument("query")
@click.option("--kind", type=click.Choice(KINDS), help="Only search references of this kind.")
@click.option("--ref", help="Only search this reference.")
@click.option("--limit", type=click.IntRange(1, 50), default=10, show_default=True)
@click.option("--all", "match_all", is_flag=True, help="Require every word of the query, not just some.")
@click.option("--figures", is_flag=True, help="Search the library's pictures, not its text.")
@click.option("--role", help="Only files with this role, such as syllabus or assignment.")
@where_option
@uses_option
@uses_as_option
@click.pass_obj
def refs_search(root: Path, query: str, kind: str | None, ref: str | None, limit: int, match_all: bool,
                figures: bool, role: str | None, where: tuple[str, ...], uses: str | None, uses_as: str | None) -> None:
    """Full-text search across the library. Results are sections, best match first.

    With --figures, results are pictures: found by the slide, page or heading they were on,
    the text around them, and their description once someone has looked and written one.
    """
    if figures:
        if role or uses or uses_as:
            fail("--role, --uses and --uses-as apply to text; a figure search can be narrowed with --ref, --kind "
                 "and --where")
        _with_library(root, lambda library: library.search_figures(query, kind, ref, limit, match_all, _where(where)))
    _with_library(root, lambda library: library.search(query, kind, ref, limit, match_all, role, _where(where), uses,
                                                               uses_as))


@refs.command("figure")
@click.argument("figure", required=False)
@click.option("--describe", help="Record what the figure shows, after looking at it, as its alt text in its page; "
                                 "\"decorative\" says it carries nothing. Use - to read it from stdin.")
@click.option("--batch", "manifest", type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path),
              help="Instead of FIGURE and --describe: a JSON list (or - for stdin) of {\"figure\", \"description\"}.")
@click.pass_obj
def refs_figure(root: Path, figure: str | None, describe: str | None, manifest: Path | None) -> None:
    """Show one figure from a figure search: its picture's path, where it came from, and what is known of it.

    For many descriptions, give `--batch MANIFEST` instead: they are recorded in the order listed and the
    search index is rebuilt once at the end. A figure that cannot be described is listed under `failed` and
    the others still are; the command then exits non-zero.
    """
    if manifest is not None:
        if figure or describe is not None:
            fail("give either --batch MANIFEST or FIGURE --describe TEXT, not both")
        from course_copilot.refs.ingest import _read

        try:
            entries = json.loads(_read(manifest, "batch manifest"))
        except json.JSONDecodeError as exc:
            fail(f"the batch manifest is not valid JSON: {exc}")
        if not isinstance(entries, list):
            fail("the batch manifest must be a JSON list of {\"figure\", \"description\"}")
        from course_copilot.refs.store import Library

        with Library(root) as library:
            result = library.describe_figures(entries)
        emit({"ok": not result["failed"], **result}, 1 if result["failed"] else 0)
    if not figure:
        fail("give FIGURE, or --batch MANIFEST")
    if describe == "-":
        describe = frontmatter.read_stdin()
    if describe is not None:
        _with_library(root, lambda library: library.describe_figure(figure, describe))
        return
    _with_library(root, lambda library: library.figure(figure))


@refs.command("use")
@click.argument("figure")
@click.option("--in", "item", help="Id or path of the course file the figure will go in, to get a link that works from there.")
@path_option
@click.pass_obj
def refs_use(root: Path, figure: str, item: str | None, path: Path) -> None:
    """Copy FIGURE from the library into this course's media/ and record where it came from.

    The source is written to text/credits.md, and the result carries the markdown to
    paste and a credit line to put under it.
    """
    from course_copilot.credits import use_figure

    from course_copilot.refs.store import Library

    course_root, course = open_course(path)
    with Library(root) as library:
        result = use_figure(library, figure, course_root, course, item)
    homepage.refresh(course_root, course)
    emit({"ok": True, **result})


@refs.command("get")
@click.argument("section")
@click.pass_obj
def refs_get(root: Path, section: str) -> None:
    """Print the full text of one section from a search result, with what is needed to cite it."""
    _with_library(root, lambda library: library.get(section))


@refs.command("remove")
@click.argument("ref")
@click.pass_obj
def refs_remove(root: Path, ref: str) -> None:
    """Delete a reference: its folder and its entries in the search index."""
    _with_library(root, lambda library: library.remove(ref))


@refs.command("meta")
@click.argument("ref")
@click.argument("changes", nargs=-1, metavar="[FIELD=VALUE]...")
@click.pass_obj
def refs_meta(root: Path, ref: str, changes: tuple[str, ...]) -> None:
    """Set details of REF that searches can filter on, such as institution=MIT, level=undergraduate or
    part_of=<course id>, or its author, author="E. F. Codd". FIELD= with nothing after it removes a
    detail. With no changes, shows them.

    \b
    A value is kept as written, except
      "tools=[sqlite, postgresql]"                  a list: --where tools=sqlite matches one item
      "grading={homework: 50, final: 50}"           a mapping: --where grading=homework matches a key,
                                                    --where grading.homework=50 a key's value
    A mapping's whole numbers are numbers; its other values are kept as written, or lists.
    starts=2025-01-06, a course's first teaching day, also gives the week of each dated when in
    `course refs outline` and `course refs topics`."""
    if not changes:
        _with_library(root, lambda library: {key: value for key, value in library.show(ref).items()
                                             if key in ("ref", "title", "author", "details", "part_of", "parts")})
    _with_library(root, lambda library: library.set_details(ref, _pairs(changes, clear=True)))


@refs.command("role")
@click.argument("ref")
@click.argument("files", nargs=-1, required=True, metavar="FILE...")
@click.option("--as", "role", help="The role, such as syllabus, schedule, lecture, assignment, exam or reading.")
@click.option("--clear", is_flag=True, help="Remove the files' role.")
@click.pass_obj
def refs_role(root: Path, ref: str, files: tuple[str, ...], role: str | None, clear: bool) -> None:
    """Label text files of REF (paths as `course refs show` lists them) with the part they play in it."""
    if bool(role) == clear:
        fail("give the role with --as, or --clear to remove it")
    _with_library(root, lambda library: library.set_role(ref, None if clear else role, list(files)))


@refs.command("organize")
@click.argument("ref")
@click.argument("outline", type=click.Path(exists=True, dir_okay=False, allow_dash=True, path_type=Path))
@click.pass_obj
def refs_organize(root: Path, ref: str, outline: Path) -> None:
    """Put REF's text files in units, from OUTLINE (YAML or JSON, or - for stdin), and list them so in its index.md.

    \b
    units:
      - title: Unit 3. Aggregation
        items:
          - file: topic03.pdf.md   # as `course refs show` names it
            parts:                 # lectures inside one file, by the page each starts on
              - {title: GROUP BY, page: 1, when: week 2 Fri}
          - file: hw3.md
            when: week 3 Wed       # the course's own words; also optional: true, track: <name>
            topics: [grouping]     # what it teaches, short words; also on a unit or a part
            assessment: {due: [{at: week 4 Wed}], graded: true}   # kept in hw3.md's metadata
            items:
              - file: HW3.java.md  # files that go with it

    A file may be listed more than once; its assessment is given once. A unit's topics show as a
    "Topics: a, b" line under its heading in index.md, an item's or part's as a "topics: a, b" tag; a topic
    has no ',' or ' · ' in it. `week`, which `course refs outline` adds, is ignored. Files in a placed file's folder
    (src0/ with src0.pdf.md) go under it unless listed; others in no unit are listed last as not placed.
    The whole outline is checked first, and nothing is written while any problem is left.
    `course refs outline` gives it back in this form.
    """
    from course_copilot.refs import RefsError
    from course_copilot.refs.ingest import _read

    try:
        data = yaml.safe_load(_read(outline, "outline"))
    except yaml.YAMLError as exc:
        raise RefsError(f"the outline is not valid YAML or JSON: {exc}") from exc
    _with_library(root, lambda library: library.organize(ref, data))


@refs.command("outline")
@click.argument("ref")
@click.pass_obj
def refs_outline(root: Path, ref: str) -> None:
    """REF's units as `course refs organize` takes them (`outline`), and the files in none (`unplaced`).

    Every `when`, and every `at` of an assessment's `due` entries, that names a week has the number beside
    it as `week`: N for "week N ...", and for a date, when REF has a `starts` detail, the calendar week
    (Monday to Sunday) counted from the one holding `starts` as week 1 (0 or less before it). It is derived
    each time, never stored, and `organize` ignores it."""
    _with_library(root, lambda library: library.outline(ref))


@refs.command("topics")
@click.option("--topic", help="One topic: where each reference in scope teaches it, or why it does not.")
@click.option("--kind", type=click.Choice(KINDS), default="course", show_default=True)
@click.option("--ref", help="Only this reference.")
@where_option
@click.pass_obj
def refs_topics(root: Path, topic: str | None, kind: str, ref: str | None, where: tuple[str, ...]) -> None:
    """The topics references' outlines name (`topics:` on a unit, an item or a part; see `course refs organize`),
    across the own and shared libraries. Topics match ignoring case.

    \b
    Without --topic, the words in use:
      topics: [{topic, count (places tagged), refs (that carry it)}], sorted by topic,
      without_topics: organized references naming none, not_organized: references with no units.
    With --topic, for each reference in scope, either
      {ref, title, path, units: [{unit, on: unit|items, files: [{file, title, page?, when?, week?}],
                                  graded: [{file, title, assessment}]}]}
    or {ref, title, missing: <why>}. A unit's topics apply to everything in it; an item's to it and what is
    under it; a part's to that part. `graded` is every graded file of the unit. `week` is derived as in
    `course refs outline`.
    """
    _with_library(root, lambda library: library.topics(topic, kind, ref, _where(where)))


@refs.command("copy")
@click.argument("ref")
@click.pass_obj
def refs_copy(root: Path, ref: str) -> None:
    """Copy REF from a shared library into your own, where it can be changed. The copy hides the shared one."""
    _with_library(root, lambda library: library.copy(ref))


def _shared_checkout(path: Path) -> Path:
    from course_copilot.refs.shared import MARKER, find_library_root

    found = find_library_root(path)
    if found is None:
        fail(f"no {MARKER} found in {path.resolve()} or any parent folder, so this is not a shared library. "
             f"Change into a checkout of one, or make this folder one with `course refs new-library --title \"<title>\"`.")
    return found


library_path_option = click.option("--path", type=click.Path(exists=True, file_okay=False, path_type=Path), default=".",
                                   help="Any folder inside the shared library's checkout. Defaults to the current folder.")


@refs.command("share")
@click.argument("refs_", metavar="REF...", nargs=-1, required=True)
@library_path_option
@click.pass_obj
def refs_share(root: Path, refs_: tuple[str, ...], path: Path) -> None:
    """Copy each REF from your own library into the shared library checked out here, for review and publishing.

    Run it in a checkout of the shared library's repo. It copies the references, refreshes the
    library's index.md, raises the plugin's version once and checks the result once. It never commits.
    """
    from course_copilot.refs.publish import share, share_many

    checkout = _shared_checkout(path)
    if len(refs_) == 1:
        _with_library(root, lambda library: share(library, refs_[0], checkout))
    _with_library(root, lambda library: share_many(library, list(refs_), checkout))


@refs.command("check")
@click.option("--fix", is_flag=True, help="Rewrite the library's index.md and slide lists if they are out of date, "
              "and convert figures that are not PNG, JPG or an animated GIF to PNG; keep one copy of each picture "
              "and shrink oversized ones, as `course refs convert-figures` does; make the pictures of PDF "
              "pages that are missing or out of date.")
@library_path_option
def refs_check(fix: bool, path: Path) -> None:
    """Check the shared library checked out here before it is published: every reference readable,
    indexed, and the homepage up to date. Fails if anything is wrong."""
    from course_copilot.refs.publish import check

    result = check(_shared_checkout(path), fix)
    if result["problems"]:
        emit({"ok": False, "error": f"{len(result['problems'])} problem(s) in the shared library; see `problems`.",
              **result}, 1)
    emit({"ok": True, **result})


@refs.command("new-library")
@click.argument("folder", type=click.Path(file_okay=False, path_type=Path), default=".")
@click.option("--title", required=True, help="What the library is, such as \"Cazoodle reference courses\".")
@click.option("--name", help="Its id, shown on every search result from it. Defaults to a slug of the folder's name.")
def refs_new_library(folder: Path, title: str, name: str | None) -> None:
    """Make FOLDER, usually a fresh checkout of an empty repo, a shared library that can be published as a plugin."""
    from course_copilot.refs.publish import new_library

    emit({"ok": True, **new_library(folder, title, name)})


@refs.command("reindex")
@click.pass_obj
def refs_reindex(root: Path) -> None:
    """Rebuild the search index from the markdown files, after editing them by hand.

    Fails, with the details, if any reference could not be indexed.
    """
    from course_copilot.refs.store import Library

    with Library(root) as library:
        result = library.reindex()
    if result["failed"]:
        names = ", ".join(entry["ref"] for entry in result["failed"])
        emit({"ok": False, "error": f"{len(result['failed'])} reference(s) could not be indexed: {names}. "
                                    f"See `failed` for the reason; fix each file and run this again.", **result}, 1)
    emit({"ok": True, **result})
