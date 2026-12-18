"""Command line entry point. Every command prints JSON on stdout so agents can parse it."""

import json
import sys
import traceback
from pathlib import Path

import click
import yaml
from pydantic import ValidationError

from course_copilot import frontmatter, homepage
from course_copilot.content import add_item, link_map, organize, outline, place_course_wide
from course_copilot.errors import CourseCopilotError
from course_copilot.model import Course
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
        except CourseCopilotError as exc:
            # What a user can act on, whichever command it came from.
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
def init(path: Path, title: str, preset: str, no_git: bool) -> None:
    """Turn PATH (default: current folder) into a course repo, under git unless it already is."""
    emit({"ok": True, **init_course(path, title, preset, git=not no_git)})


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
          - type: lab                                                  # its text taken from a file
            source: "Week 1/lab1.docx"
            when: week 1 Fri
            items:                                                     # files that go with it
              - {type: document, source: "Week 1/lab1-solutions.pdf"}
          - {type: lecture, source: notes/guest.md, url: "https://..."}  # written out by you, with its URL
          - {type: assignment, title: Midterm, pending: what is needed}  # a stub: not readable yet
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
    are rewritten. A folder's README.md or index.md becomes a document at the start of its
    unit, and its other files go under media/. A caption file (.srt, .vtt)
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
    from course_copilot.convert.parse import parse_file

    if pdf is not None:
        from course_copilot.convert.render import RENDERED_SUFFIXES, render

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
@click.option("--ref", help="List the files that cite this reference, by its id in the library (ref:<id> links).")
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


@main.command("calendar")
@path_option
def calendar_cmd(path: Path) -> None:
    """The course's term week by week, from text/calendar.md: the date of every meeting, and the days without classes."""
    from course_copilot.calendar import calendar

    root, _ = open_course(path)
    emit({"ok": True, **calendar(root)})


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
