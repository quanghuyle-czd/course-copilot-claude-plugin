"""Bring existing material into a course.

Each source becomes a text file, `text/<id>.md`, with a metadata block, keeping its own text.
Markdown is taken as it is. Slides, PDFs, Word documents, web pages and plain text are
converted to markdown, with its pictures under media/<id>/. A source in the instructor's own
folder is read where it is and never moved; one from anywhere else is copied to sources/. A caption file (SRT, WebVTT) becomes a transcript in sections a few minutes long,
linked to that moment of the recording when its URL is given. Anything else can still come
in, as markdown that whoever could read it has written, labelled with where it came from and
what read it.

A folder of material becomes a unit of the outline. Links between the sources, and from them
to pictures and other files, are rewritten to keep working.
"""

import copy
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from course_copilot import frontmatter, homepage, textfile
from course_copilot.content import (ContentError, check, check_type, choose_id, current_units, find_node, place,
                                    write_item, write_outline)
from course_copilot.ids import slugify
from course_copilot.lock import locked
from course_copilot.markdown import relative_links, rewrite_links
from course_copilot.materials import (LINK_SUFFIX, Record, is_clutter, original_of, own_meta, place_for, placed, visible_files,
                                       write_link)
from course_copilot.model import CORE_FIELDS, Course
from course_copilot.convert import ConvertError
from course_copilot.outline import ASSESSMENT, WEEK, as_data
from course_copilot.convert.parse import parse_file
from course_copilot.markdown import first_heading
from course_copilot.convert.transcript import MEDIA_SUFFIXES, to_markdown
from course_copilot.workspace import MEDIA_DIR, TEXT_DIR, files_home, listed_files, scan, taken_ids

MARKDOWN_SUFFIXES = (".md", ".markdown")
# Converted to markdown on the way in. The original is kept, because conversion loses layout and pictures' places.
CAPTION_SUFFIXES = (".srt", ".vtt")
CONVERTED_SUFFIXES = (".pptx", ".pdf", ".docx", ".html", ".htm", ".txt") + CAPTION_SUFFIXES
CONTENT_SUFFIXES = MARKDOWN_SUFFIXES + CONVERTED_SUFFIXES
# Formats whose own headings are not a title: a PDF's first heading is "Page 1", a deck's is "Slide 1".
_NAMED_BY_FILE = (".pptx", ".pdf")
_README_NAMES = ("index.md", "readme.md")  # a folder's own description, if it has one
# Stands in for the folder a converted file's pictures will live in, until its id is known.
MEDIA_BASE = "course-media://"
# Keys of an outline item that place it or say what to make; every other key of a new item is its metadata.
_OUTLINE_KEYS = {"file", "title", "when", WEEK, "optional", "track", "topics", "parts", "items", ASSESSMENT}
_NEW_KEYS = {"type", "id", "source"}


@dataclass
class _Loaded:
    """One source, read and if need be converted."""

    meta: dict
    body: str
    title: str | None  # what the source calls itself, if it says
    original: Path | None = None  # a converted file, which the text links to
    media: list[tuple[str, bytes]] = field(default_factory=list)  # pictures pulled out of it
    url: str | None = None  # where it is online, such as the recording a caption file transcribes


@dataclass
class _Plan:
    """One text file about to be written."""

    origin: str  # what it is made from, for the report
    source: Path | None  # the file whose text it keeps; None when there is none, or it did not come from a file
    type: str
    title: str
    id: str
    loaded: _Loaded | None = None
    keep_as: str = ""  # where under sources/ a copy of a source from elsewhere goes, unless something is there
    extra: dict = field(default_factory=dict)  # metadata given by whoever asked, on top of the source's own

    @property
    def path(self) -> str:
        return f"{TEXT_DIR}/{self.id}.md"

    @property
    def file(self) -> str:
        return f"{self.id}.md"


def _natural(path: Path) -> list:
    """Sort key that puts `2 intro` before `10 review`."""
    return [(0, int(part)) if part.isdigit() else (1, part.lower()) for part in re.split(r"(\d+)", path.name) if part]


def _tidy(name: str) -> str:
    """A title from a file or folder name: `03_sampling-bias` reads as `Sampling bias`."""
    text = " ".join(re.sub(r"[-_]+", " ", re.sub(r"^[\d\s._)\-]+", "", name)).split()) or name
    return text[0].upper() + text[1:] if text.islower() else text


def _stated_title(meta: dict) -> str | None:
    title = meta.get("title")
    return title.strip() if isinstance(title, str) and title.strip() else None


def load_source(path: Path, recording: str | None = None) -> _Loaded:
    """Read one source file as markdown, converting it if it is not markdown already.

    `recording` is the URL of the video or audio a caption file transcribes.
    """
    suffix = path.suffix.lower()
    if suffix in CAPTION_SUFFIXES:
        try:
            text = textfile.read(path)
        except OSError as exc:
            raise ContentError(f"{path}: {exc}") from exc
        title = _tidy(path.stem)
        body = to_markdown(text, recording or "", title)
        return _Loaded({}, body, title, original=path, url=recording)
    if suffix in MARKDOWN_SUFFIXES:
        try:
            meta, body = frontmatter.split(textfile.read(path))
        except (OSError, ValueError) as exc:
            raise ContentError(f"{path}: {exc}") from exc
        return _Loaded(meta, body, _stated_title(meta) or first_heading(body))
    if suffix == ".epub":
        raise ContentError(f"{path}: a book is reference material, not course content; cite it from the reference library instead")
    if suffix in (".doc", ".ppt"):
        raise ContentError(f"{path}: this is the old Office format; save it as {suffix}x and use that")
    if suffix not in CONVERTED_SUFFIXES:
        raise ContentError(
            f"{path}: cannot be converted (supported: {', '.join(CONTENT_SUFFIXES)}). If you can read it another "
            f"way, write its content out as markdown and pass that with `course adopt - --origin ...`"
        )
    try:
        parsed = parse_file(path, path.name, media_base=MEDIA_BASE)
    except ConvertError as exc:
        raise ContentError(str(exc)) from exc
    # The converter files pictures under the source's name; here they sit beside the kept original instead.
    own = f"{path.name}/"
    body = parsed.documents[0].markdown.replace(MEDIA_BASE + own, MEDIA_BASE)  # a deck's second document is not content
    media = [(name.removeprefix(own), data) for name, data in parsed.media]
    title = None if suffix in _NAMED_BY_FILE else first_heading(body)
    return _Loaded({}, body, title, original=path, media=media)


def _visible(folder: Path) -> list[Path]:
    return sorted((entry for entry in folder.iterdir() if not is_clutter(entry.name)
                   and not entry.name.endswith(LINK_SUFFIX)), key=_natural)


def _files(folder: Path) -> list[Path]:
    return [path for path in visible_files(folder) if not path.name.endswith(LINK_SUFFIX)]


def relink(body: str, source: Path, dest: Path, root: Path, mapping: dict[Path, str],
           outside: list[tuple[str, str]] | None = None) -> str:
    """Text whose links were written relative to `source`, pointing at where those things are now from `dest`.

    `mapping` gives the place in the course of what was brought in. Links to files outside the course are added
    to `outside` as (link, what it points to).
    """
    def change(target: str) -> str | None:
        old = Path(os.path.normpath(source.parent / target))
        if old in mapping:
            new = root / mapping[old]
        elif old.exists():
            new = old
            if outside is not None and not old.is_relative_to(files_home(root)):
                outside.append((target, str(old)))
        else:
            return None  # already broken: `course validate` will report it
        try:
            relative = Path(os.path.relpath(new, dest.parent)).as_posix()
        except ValueError:  # on another drive: no relative path exists, so the link is left as it was
            return None
        return relative + "/" if target.endswith("/") else relative

    return rewrite_links(body, change)


def _finish(root: Path, course: Course, plans: list[_Plan], assets: list[tuple[Path, str]],
            mapping: dict[Path, str], move: bool = False, folders: list[Path] = (),
            beside: list[Path] = ()) -> dict:
    """Write everything planned: repair links, write the files, keep originals and pictures."""
    outside: list[dict] = []
    written = []
    kept: list[tuple[Path | bytes, str]] = list(assets)
    home = files_home(root)
    record = Record.load(root)
    places: dict[str, Path] = {}  # given out under sources/ to copies not written yet
    made_from: dict[str, str] = {}  # text file -> the material it was made from
    online: list[str] = []
    for plan in plans:
        loaded = plan.loaded
        body = loaded.body if loaded else None
        extra = {}
        up = "../" * (len(Path(plan.path).parts) - 1)
        if loaded:
            if plan.source is not None:
                away: list[tuple[str, str]] = []
                body = relink(body, plan.source, root / plan.path, root, mapping, away)
                outside += [{"file": plan.path, "link": link, "points_to": to} for link, to in away]

            # Where it came from, never how it was read: where it is online and the original kept beside it.
            provenance: dict = {"url": loaded.url} if loaded.url else {}
            # Markdown with a URL was written out by whoever read it there: that is its source, not the file.
            transcribed = loaded.original is None and (loaded.url or plan.extra.get("url"))
            if plan.source is not None and plan.source.is_relative_to(home) and not transcribed:
                made_from[plan.file] = plan.source.relative_to(home).as_posix()  # it stays where its owner put it
            elif plan.source is not None and not transcribed:
                place = place_for(root, plan.keep_as or plan.source.name, plan.source, places)
                made_from[plan.file] = (root / place).relative_to(home).as_posix()
                kept.append((plan.source, place))
            kept += [(data, f"{MEDIA_DIR}/{plan.id}/{name}") for name, data in loaded.media]
            body = body.replace(MEDIA_BASE, f"{up}{MEDIA_DIR}/{plan.id}/")
            extra = {key: value for key, value in loaded.meta.items() if key not in CORE_FIELDS}
            extra.update({key: value for key, value in provenance.items() if key not in extra})
            if plan.file in made_from:
                extra["original"] = Path(os.path.relpath(home / made_from[plan.file], (root / plan.path).parent)).as_posix()

        # What the caller says, such as where something came from, wins over what the conversion found.
        extra.update(plan.extra)
        write_item(root, course, plan.type, plan.title, plan.id, extra, body)
        entry = {"id": plan.id, "type": plan.type, "path": plan.path}
        if plan.origin:
            entry["from"] = plan.origin
        if loaded and loaded.media:
            entry["pictures"] = [f"{MEDIA_DIR}/{plan.id}/{name}" for name, _ in loaded.media]
        written.append(entry)
        url = extra.get("url")
        if isinstance(url, str) and url.startswith(("http://", "https://")) and plan.file not in made_from:
            if link := write_link(root, course, plan.file, plan.title, url, read=not extra.get("pending")):
                online.append(link)

    for source, dest in kept:
        (root / dest).parent.mkdir(parents=True, exist_ok=True)
        if isinstance(source, bytes):
            (root / dest).write_bytes(source)
        else:
            shutil.copy2(source, root / dest)

    for plan in plans:
        if plan.file in made_from:
            record.imported(plan.file, made_from[plan.file], plan.loaded.title, [name for name, _ in plan.loaded.media],
                            own_meta(plan.loaded.meta))
    for source in [source for source, _ in assets if source.is_relative_to(home)] + list(beside):
        record.keep(source.relative_to(home).as_posix())
    record.save()

    if move:
        # Remove only what was taken, then any folder that left empty. Hidden files are never touched.
        tops = list(folders)  # the folders adopted whole
        emptied_ok = set(tops)
        taken = [plan.source for plan in plans if plan.source] + [source for source, _ in kept if isinstance(source, Path)]
        for original in dict.fromkeys(taken):
            if original.is_relative_to(home):
                continue  # the instructor's own copy, which the course is made from where it is
            original.unlink(missing_ok=True)
            emptied_ok.update(above for above in original.parents if any(above.is_relative_to(top) for top in tops))
        for emptied in sorted(emptied_ok, key=lambda path: -len(path.parts)):
            try:
                emptied.rmdir()
            except OSError:
                pass  # something that was not taken is still in it

    result = {"written": written, "assets": [{"from": str(source), "to": dest} for source, dest in assets]}
    if recordings := [dest for source, dest in assets if source.suffix.lower() in MEDIA_SUFFIXES]:
        # Kept like any other file, but recordings are large: the user may rather host them and link.
        result["recordings"] = recordings
    if beside:
        result["not_indexed"] = [path.relative_to(home).as_posix() for path in beside]
    if online:
        result["online"] = online
    if outside:
        # These links work on this machine only; the files they point at are not in the course repo.
        result["links_outside_the_course"] = outside
    return result


@locked
def adopt(root: Path, course: Course, sources: list[Path], type_name: str, unit: str | None = None,
          move: bool = False, title: str | None = None,
          origin: str | None = None, recording: str | None = None,
          after: str | None = None) -> dict:
    """Turn each source into course content of `type_name`, in the order given, and place it in the outline.

    A file becomes one text file, in `unit` (made if there is none of that title), after the file
    `after`, or in no unit. A folder becomes a unit named after it (or its README's heading), holding
    the content in it and in its subfolders in name order; its README becomes an `overview` at the
    unit's start, and files that are not content are copied under media/. The single source `-` is
    markdown on standard input, written by whoever could read something this tool cannot; a single
    markdown file given with `origin` is the same thing from a file. `origin` says where it came from;
    how it was read is not recorded. `recording` is the URL of the video or audio that a caption
    file among the sources transcribes. Everything is checked before anything is written. Originals
    are left in place unless `move` is set.
    """
    root = root.resolve()
    check_type(course, type_name)
    if unit and after:
        raise ContentError("say where it goes with --unit or --after, not both")
    # Content written out by whoever read something this tool cannot: one piece, on standard input or in a file.
    piped = bool(origin) or [str(source) for source in sources] == ["-"]
    if piped:
        if not origin:
            raise ContentError("content written out from a source needs --origin: the URL it came from")
        if not origin.startswith(("http://", "https://")):
            raise ContentError("--origin is the http or https URL the content came from; say anything else about "
                               "where it is in the content itself")
        written = sources[0]
        if len(sources) != 1 or (str(written) != "-" and not (
                written.is_file() and written.suffix.lower() in MARKDOWN_SUFFIXES)):
            raise ContentError("--origin describes one piece of markdown: pass `-` to read it from "
                               "standard input, or one markdown file")
    elif any(str(source) == "-" for source in sources):
        raise ContentError("`-` reads one piece of content from standard input; it cannot be mixed with other sources")
    elif title:
        raise ContentError("--title names content written out from a source, which also needs --origin")
    if recording is not None:
        if not recording.startswith(("http://", "https://")):
            raise ContentError("--recording is the http or https URL where the recording is hosted")
        if piped or len(sources) != 1 or sources[0].suffix.lower() not in CAPTION_SUFFIXES:
            raise ContentError(f"--recording goes with one caption file ({', '.join(CAPTION_SUFFIXES)}): "
                               f"the URL of the video or audio it transcribes")

    nodes, found = scan(root, course)
    taken = taken_ids(nodes, found)
    if after:
        after = find_node(nodes, after).file
    units = current_units(root)
    if after and after not in listed_files(units):
        raise ContentError(f"'{after}' is not in the outline, so nothing can go after it")

    plans: list[_Plan] = []
    placements: list[tuple[str | None, str]] = []  # (unit, file), in order
    assets: list[tuple[Path, str]] = []
    beside: list[Path] = []  # the instructor's files with no text to index, which stay where they are
    mapping: dict[Path, str] = {}  # where each original ends up, relative to the course root
    problems: list[str] = []
    linked: set[Path] = set()  # files the notes link to: these are attachments, not content of their own

    indexed = {files_home(root) / material: node.path for node in nodes if (material := original_of(root, node))}
    already: dict[Path, str] = {}  # named, or in a folder named, and in the index as it is

    def is_content(path: Path) -> bool:
        suffix = path.suffix.lower()
        return suffix in MARKDOWN_SUFFIXES or (suffix in CONVERTED_SUFFIXES and path not in linked)

    def read(path: Path) -> _Loaded | None:
        try:
            return load_source(path, recording)
        except ContentError as exc:
            problems.append(str(exc))
            return None

    def take_file(path: Path, in_unit: str | None, kind: str = type_name, keep_as: str = "") -> None:
        if path in indexed:
            already[path] = mapping[path] = indexed[path]
            return
        if (loaded := read(path)) is None:
            return
        name = (loaded.title or _tidy(path.stem)).strip()
        new_id = choose_id(name, kind, taken, prefix=in_unit)
        taken.add(new_id)
        plan = _Plan(str(path), path, kind, name, new_id, loaded, keep_as)
        mapping[path] = plan.path
        plans.append(plan)
        placements.append((in_unit, plan.file))

    def take_assets(path: Path, folder: Path, slug: str) -> None:
        if path.is_relative_to(files_home(root)) and files_home(root) != root:
            beside.extend([path] if path.is_file() else _files(path))  # links lead to it where it is
            return
        if path.is_dir():
            mapping[path] = f"{MEDIA_DIR}/{slug}/{path.relative_to(folder).as_posix()}"
        for file in [path] if path.is_file() else _files(path):
            dest = f"{MEDIA_DIR}/{slug}/{file.relative_to(folder).as_posix()}"
            if (root / dest).exists():
                problems.append(f"{file}: {dest} already exists")
            assets.append((file, dest))
            mapping[file] = dest

    def take_folder(path: Path) -> None:
        entries = _visible(path)
        readme = next((entry for entry in entries if entry.is_file() and entry.name.lower() in _README_NAMES), None)
        heading = None
        if readme is not None:
            try:
                heading = first_heading(frontmatter.split(textfile.read(readme))[1])
            except (OSError, ValueError):
                heading = None
        in_unit = unit or (heading or _tidy(path.name)).strip()
        slug = slugify(in_unit) or slugify(path.name) or "folder"
        if readme is not None:
            take_file(readme, in_unit, "overview", f"{path.name}/{readme.name}")

        def visit(folder: Path) -> None:
            for entry in _visible(folder):
                if entry == readme:
                    continue
                if entry.is_dir() and any(is_content(file) for file in _files(entry)):
                    visit(entry)
                elif entry.is_file() and is_content(entry):
                    take_file(entry, in_unit, keep_as=f"{path.name}/{entry.relative_to(path).as_posix()}")
                else:
                    take_assets(entry, path, slug)

        visit(path)

    if piped:
        try:
            text = (frontmatter.read_stdin() if str(sources[0]) == "-"
                    else textfile.read(sources[0]))
        except OSError as exc:
            raise ContentError(f"{sources[0]}: {exc}") from exc
        try:
            meta, body = frontmatter.split(text)
        except ValueError:
            meta, body = {}, text
        if not body.strip():
            raise ContentError("no content arrived" if str(sources[0]) == "-" else f"{sources[0]} is empty")
        name = title or _stated_title(meta) or first_heading(body)
        if not name:
            raise ContentError("the content has no title or heading; pass --title")
        new_id = choose_id(name, type_name, taken, prefix=unit)
        plan = _Plan(origin, None, type_name, name, new_id,
                     _Loaded(meta, body, name, url=origin))
        plans.append(plan)
        placements.append((unit, plan.file))
    else:
        paths = [placed(source, files_home(root)) for source in sources]
        # A PDF or slide deck that the notes link to is an attachment to them, not a lecture of its own.
        for top in paths:
            for note in ([top] if top.is_file() else _files(top) if top.is_dir() else []):
                if note.suffix.lower() in MARKDOWN_SUFFIXES:
                    try:
                        targets = relative_links(textfile.read(note))
                    except OSError:
                        continue
                    linked.update(Path(os.path.normpath(note.parent / target)) for target in targets)
        for source, path in zip(sources, paths):
            if not path.exists():
                problems.append(f"{source}: no such file or folder")
            elif path == files_home(root):
                problems.append(f"{source}: this is the whole folder; name the folders and files inside it that belong to the course")
            elif path.is_relative_to(root / TEXT_DIR):
                problems.append(f"{source}: already part of the course; use `course organize` to rearrange it")
            elif root.is_relative_to(path):
                problems.append(f"{source}: this holds the course's own folder; name the folders and files inside it instead")
            elif path.name.endswith(LINK_SUFFIX):
                problems.append(f"{source}: this says where online material is; read that, write it out as markdown and "
                                f"pass it with --origin")
            elif path.is_dir():
                take_folder(path)
            else:
                take_file(path, unit)
    if problems:
        raise ContentError("nothing was adopted; fix these and run it again:\n" + "\n".join(problems))
    if not plans:
        raise ContentError("found nothing to adopt" + (": already in the index, as " + ", ".join(already.values())
                                                       if already else ""))

    done = _finish(root, course, plans, assets, mapping, move,
                   [] if piped else [path for path in paths if path.is_dir()], beside)
    previous = after
    for in_unit, file in placements:
        if previous:
            place(units, file, after=previous)
            previous = file
        else:
            place(units, file, in_unit)
    homepage.write(root, course, units)
    result = {"adopted": done.pop("written"), **done, "originals": "removed, except the ones in the user's own folder"
              if move else "left in place"}
    if already:
        result["already_indexed"] = [{"material": path.relative_to(files_home(root)).as_posix(), "text": text}
                                     for path, text in already.items()]
    if piped:
        result["originals"] = f"not stored; linked as {origin}"
    if not (unit or after) and any(in_unit is None for in_unit, _ in placements):
        result["note"] = ("files given on their own are listed under \"Not placed\"; pass --unit or --after, or place "
                          "them with `course organize`")
    return result


@locked
def import_outline(root: Path, course: Course, data: object, base: Path | None = None) -> dict:
    """Add a whole outline at once, creating the files it names by `type` and placing every item.

    `data` has the shape `course organize` takes: `units`, each with a `title` and `items`. An item
    with `file` places a file the course already has. An item with `type` makes a new one: its
    `title` (or its source's), an `id` if wanted, and `source`, a file its text is taken
    from (markdown, slides, PDF, Word, HTML, text, captions); without one it is a stub from its
    heading. Any other key of a new item is its metadata; `when`, `optional`, `track`,
    `topics`, `items` and `assessment` place and describe it as in `course organize`. Units whose
    title the course already has get the items appended; others are added after them. Nothing is
    written unless the whole outline is sound.
    """
    root = root.resolve()
    base = (base or Path.cwd()).resolve()
    if isinstance(data, list):
        data = {"units": data}
    if not isinstance(data, dict) or not isinstance(data.get("units"), list):
        raise ContentError("the outline is a mapping with `units:`, a list of units, each with a title and items")
    if not data["units"]:
        raise ContentError("the outline is empty; give `units:`, each with a title and items")
    data = copy.deepcopy(data)
    nodes, found = scan(root, course)
    taken = taken_ids(nodes, found)
    problems: list[str] = []
    plans: list[_Plan] = []
    mapping: dict[Path, str] = {}
    pages: dict[str, set[int]] = {}

    def prepare(items: object, where: str, unit_title: str | None) -> None:
        for position, item in enumerate(items if isinstance(items, list) else [], 1):
            if not isinstance(item, dict):
                continue
            here = f"{where} item {position}"
            if "type" in item or "source" in item:
                make(item, here, unit_title)
            prepare(item.get("items"), here, unit_title)

    def make(item: dict, here: str, unit_title: str | None) -> None:
        type_name = item.get("type")
        if type_name not in course.item_types:
            problems.append(f"{here}: type '{type_name}' is not a type declared in course.yaml "
                            f"({', '.join(course.item_types)})")
            return
        if "file" in item:
            problems.append(f"{here}: give `file` to place a file the course has, or `type` to make one, not both")
            return
        loaded = path = None
        if (source := item.get("source")) is not None:
            path = placed(base / Path(str(source)).expanduser(), files_home(root))
            if path.name.endswith(LINK_SUFFIX):
                problems.append(f"{here}: '{source}' says where online material is; read that, write it out as markdown, "
                                f"and give its `url`")
            elif not path.is_file():
                problems.append(f"{here}: source '{source}' is not a file (paths are relative to {base})")
            else:
                recording = item.get("url")
                try:
                    loaded = load_source(path, recording if isinstance(recording, str) else None)
                except ContentError as exc:
                    problems.append(f"{here}: {exc}")
        title = item.get("title")
        title = title.strip() if isinstance(title, str) and title.strip() else None
        title = title or (loaded.title if loaded else None) or (_tidy(path.stem) if path else None)
        if not title:
            problems.append(f"{here}: give it a title")
            return
        try:
            new_id = choose_id(title, type_name, taken, item.get("id"), unit_title)
        except ContentError as exc:
            problems.append(f"{here}: {exc}")
            return
        taken.add(new_id)
        extra = {key: value for key, value in item.items()
                 if key not in _OUTLINE_KEYS | _NEW_KEYS and not key.startswith("_")}
        given = Path(str(source)) if path else Path()
        # A source named from here keeps its folders; one from anywhere else keeps only its name.
        keep_as = given.as_posix() if path and not given.is_absolute() and path == placed(base / given, files_home(root)) else ""
        plan = _Plan(str(path) if path else "", path, type_name, title, new_id, loaded, keep_as, extra)
        plans.append(plan)
        if path is not None:
            mapping[path] = plan.path
        from course_copilot.convert import page_blocks

        pages[plan.file] = set(page_blocks(loaded.body)) if loaded else set()
        for key in list(item):
            if key not in _OUTLINE_KEYS:
                del item[key]
        item.pop("title", None)  # the new file's own title, not a label for it
        item["file"] = plan.file

    for number, raw_unit in enumerate(data["units"], 1):
        if isinstance(raw_unit, dict):
            prepare(raw_unit.get("items"), f"unit {number}", raw_unit.get("title"))
    if problems:
        raise ContentError("nothing was created; fix these and run it again:\n" + "\n".join(problems))

    existing = as_data(current_units(root), lambda file: None)["units"]
    by_title = {unit["title"]: unit for unit in existing}
    for raw_unit in data["units"]:
        title = raw_unit.get("title") if isinstance(raw_unit, dict) else None
        if title in by_title:
            by_title[title]["items"] = by_title[title]["items"] + list(raw_unit.get("items") or [])
            if raw_unit.get("topics"):
                by_title[title]["topics"] = raw_unit["topics"]
        else:
            existing.append(raw_unit)
    units, assessments = check(root, course, {"units": existing}, pages)

    done = _finish(root, course, plans, [], mapping)
    write_outline(root, course, units, assessments)
    done.pop("assets")
    return {"created": done.pop("written"), **done}
