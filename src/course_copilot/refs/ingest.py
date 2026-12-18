"""Add a file, a folder, a web page or a link to the library as one reference."""

import io
import re
import sys
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

from course_copilot import frontmatter
from course_copilot.ids import ID_PATTERN, slugify
from course_copilot.refs import BASES, RefsError
from course_copilot.refs import transcript as transcripts
from course_copilot.refs.split import first_heading
from course_copilot.refs.parse import fetch_image, keep_page_images
from course_copilot.refs.page_images import drop as drop_pages
from course_copilot.refs.render import RENDERED_SUFFIXES, render
from course_copilot.refs.parse import (ARCHIVE_SUFFIXES, MAX_UNPACKED_BYTES, archive_kind, gunzip, gzip_name,
                                       HTML_SUFFIXES, MAX_ARCHIVE_BYTES, MAX_IMAGE_BYTES, MEDIA_HELP, SUPPORTED_SUFFIXES,
                                       TEXT_SUFFIXES, Parsed, fetch,
                                       parse_file, parse_web_page)
from course_copilot.refs.store import (OWN, RESERVED_FIELDS, ROLE_PATTERN, VIDEO_ROLE, Document, Library,
                                       convert_media, original_of, slim_media, typed_detail, unviewable_media, url_of, work_key)


IGNORED_SHOWN = 30

NOTES_TEMPLATE = """# {title}

<!-- Notes on a source that is not stored in the library. Replace each comment with content, set
`based_on` in the metadata block above to transcript, description, notes or viewing, then run
`course refs reindex`. -->

## Summary

<!-- What it covers and who it suits, in a short paragraph. -->

## Outline

<!-- Its parts in order, with timestamps or page numbers so a reader can jump to them. -->

## Key points

<!-- The claims, examples or techniques worth citing. -->
"""


def _check_part_of(library: Library, part_of: str | None, ref_id: str | None) -> None:
    if part_of is not None and (part_of == ref_id or not library.has_files(part_of)):
        raise RefsError(f"--part-of must name a reference already in the library; '{part_of}' is not one. "
                        f"Add the course first, then its parts")


def _check_book(library: Library, kind: str, ref_id: str, url: str | None, details: dict, part_of: str | None) -> None:
    """A book stands by itself, once, however many courses use it: it is part of none, and is not added twice."""
    if kind != "book":
        return
    if part_of is not None:
        raise RefsError(f"a book stands by itself, so every course that uses it can share it: add it without --part-of, "
                        f"and link it from {part_of}'s profile by its id, `ref:{ref_id}`")
    key = work_key(kind, url, details)
    held = library.held_works("book").get(key, []) if key else []
    if others := [other for other in held if other != ref_id]:
        raise RefsError(f"the library already holds this book as '{others[0]}': link that id. To add its text or correct "
                        f"it, change that one (`course refs copy {others[0]}` first, if it is a shared library's)")


def check_details(details: dict) -> dict:
    """Details given on the command line, refused if they would overwrite what the tool records itself."""
    for key in details:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", key):
            raise RefsError(f"'{key}' is not a usable field name; use lowercase letters, digits and underscores")
        if key in RESERVED_FIELDS:
            raise RefsError(f"'{key}' is set by the tool or by its own option, not with --meta")
    return {key: typed_detail(key, value) for key, value in details.items()}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _claim_id(library: Library, ref_id: str | None, title: str, kind: str, replace: bool,
              part_of: str | None = None) -> str:
    if ref_id is None:
        ref_id = slugify(title)
        if ref_id and part_of and library.has_files(ref_id) and not replace \
                and str(library.show(ref_id).get("part_of") or "") != part_of:
            # Another course holds this work already: this course's copy is told apart by the course's id.
            ref_id = f"{ref_id}-{part_of}"
        if not ref_id:
            # A title with no Latin letters or digits: name it after its kind and keep the title in the metadata.
            number = 1
            while library.has_files(f"{kind}-{number}"):
                number += 1
            return f"{kind}-{number}"
    if not ID_PATTERN.match(ref_id):
        raise RefsError(f"'{ref_id}' is not a valid id; use lowercase letters, digits and hyphens")
    if library.has_files(ref_id) and library.library_of(ref_id) != OWN:
        raise RefsError(f"'{ref_id}' is already a reference in the shared library '{library.library_of(ref_id)}'; "
                        f"pass --id to give this one another id")
    if library.has_files(ref_id):
        if not replace:
            raise RefsError(f"reference '{ref_id}' already exists; pass --replace to overwrite it or --id to pick another id")
        library.remove(ref_id)
    return ref_id


def _walk(folder: Path) -> list[Path]:
    """Regular files in a folder, skipping hidden entries and symlinks."""
    return sorted(
        path for path in folder.rglob("*")
        if path.is_file() and not path.is_symlink()
        and not any(part.startswith(".") for part in path.relative_to(folder).parts)
    )


@dataclass
class _Found:
    """What one source turned into, before it is written anywhere."""

    origin: str
    fallback_title: str
    documents: list[Document] = field(default_factory=list)
    raw: list[tuple[str, Path | bytes]] = field(default_factory=list)
    media: list[tuple[str, bytes]] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)  # files of types that cannot be converted
    title: str | None = None
    author: str | None = None
    unpacked: bool = False  # read from inside a zip

    def take(self, parsed: Parsed) -> None:
        self.documents += parsed.documents
        self.media += parsed.media
        self.title = self.title or parsed.title
        self.author = self.author or parsed.author


def _free(name: str, taken: set[str], folder: str = "") -> str:
    """`name`, or with its folder in front (`slides-01.pdf`), or `name-2` and so on: whichever is not taken."""
    if name.lower() in taken and folder:
        prefixed = f"{slugify(folder)}-{name}"
        if prefixed.lower() not in taken:
            taken.add(prefixed.lower())
            return prefixed
    stem, suffix = (name, "") if name.startswith(".") or "." not in name else name.split(".", 1)
    candidate, number = name, 1
    while candidate.lower() in taken:
        number += 1
        candidate = f"{stem}-{number}" + (f".{suffix}" if suffix else "")
    taken.add(candidate.lower())
    return candidate


def _piped(source: str, alone: bool, taken: set[str], title: str | None, origin: str) -> _Found:
    """Text written out by whoever could read a source this tool cannot: on standard input, or in a file."""
    text = _read(Path(source), "text")
    try:
        meta, body = frontmatter.split(text)
    except ValueError:
        meta, body = {}, text
    stated = meta.get("title") if isinstance(meta.get("title"), str) else None
    name = title or stated or first_heading(body)
    if not name:
        raise RefsError("the text has no title or heading; pass --title")
    file = "text" if alone else _free(slugify(name) or "text", taken)
    document = Document(f"{file}.md", body, title=name, url=origin if "://" in origin else None)
    return _Found(origin=origin, fallback_title=name, documents=[document], title=name)


def _is_page_view(name: str, beside: set[str]) -> bool:
    """Whether a PDF is another file as it looks on the page: a deck or Word file of the same name sits beside it.

    Such a PDF is kept so its pages can be looked at, but not read: its text would only repeat the other file's.
    """
    return name.lower().endswith(".pdf") and any(f"{name[:-4]}{suffix}" in beside for suffix in (".pptx", ".docx"))


def _render_page_views(raw: list[tuple[str, Path | bytes]], beside: set[str], enabled: bool) -> tuple[list, list[dict]]:
    """PDFs of the decks and Word files that have none beside them, and which files still have no page view and why."""
    have = beside | {name for name, _ in raw}
    wanted: dict[str, tuple[str, Path | bytes]] = {}  # the PDF's name -> the file it is made from
    for name, source in raw:
        pdf = f"{name.rsplit('.', 1)[0]}.pdf"
        if name.lower().endswith(RENDERED_SUFFIXES) and pdf not in have and pdf not in wanted:
            wanted[pdf] = (name, source)
    if not wanted:
        return [], []
    if not enabled:
        return [], [{"files": sorted(name for name, _ in wanted.values()), "reason": "rendering was turned off"}]

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        paths: dict[str, Path] = {}
        for position, (pdf, (name, source)) in enumerate(wanted.items()):
            if isinstance(source, bytes):  # downloaded, so it has no file of its own yet
                source_path = Path(work) / str(position) / Path(name).name
                source_path.parent.mkdir()
                source_path.write_bytes(source)
                source = source_path
            paths[pdf] = source
        rendered = render(list(paths.values()))

    made, missing = [], {}
    for pdf, path in paths.items():
        outcome = rendered[path]
        if isinstance(outcome, bytes):
            made.append((pdf, outcome))
        else:
            missing.setdefault(outcome, []).append(wanted[pdf][0])
    return made, [{"files": sorted(files), "reason": reason} for reason, files in missing.items()]


def _gather(source: str, alone: bool, taken: set[str], beside: set[str]) -> _Found:
    """Convert one source. `alone` means it is the only source of a new reference and keeps the plain layout.

    `beside` names the files this one will be stored next to.
    """
    if source.startswith(("http://", "https://")):
        if transcripts.is_media(source):
            raise RefsError(MEDIA_HELP.format(url=source))
        fetched = fetch(source)
        if fetched.suffix in ARCHIVE_SUFFIXES or (fetched.suffix not in SUPPORTED_SUFFIXES
                                                  and archive_kind(fetched.data[:512])):
            name = _archive_stem(_free(fetched.file_name(), taken))
            found = _unpack(fetched.data, name, alone)
            found.origin = source
            for document in found.documents:
                document.url = source
            return found
        found = _Found(origin=source, fallback_title=urlparse(source).netloc)
        if fetched.suffix == ".html":
            parsed = parse_web_page(fetched.text(), source)
            name = "page"
            if not alone:
                # Several pages share one reference, so each is named after itself.
                name = _free(slugify(parsed.title or "") or slugify(urlparse(source).path) or "page", taken)
                for document in parsed.documents:
                    document.path, document.source = f"{name}.md", f"{name}.html"
            keep_page_images(parsed, source, name, fetch_image)
            for document in parsed.documents:
                document.url = source
            found.take(parsed)
            found.raw = [(f"{name}.html", fetched.data)]
        else:
            name = _free(fetched.file_name(), taken, Path(urlparse(source).path).parent.name)
            found.fallback_title = Path(name).stem
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                path = Path(folder) / name
                path.write_bytes(fetched.data)
                parsed = parse_file(path, name)
            if fetched.suffix in TEXT_SUFFIXES and len(parsed.documents) == 1:
                # A markdown file served raw (from raw.githubusercontent.com) shows pictures by paths beside it.
                keep_page_images(parsed, source, PurePosixPath(name).with_suffix("").as_posix(), fetch_image)
            found.take(parsed)
            found.raw = [parsed.raw or (name, fetched.data)]
            for document in found.documents:
                document.url = source
        return found

    path = Path(source).expanduser()
    if not path.exists():
        raise RefsError(f"{source}: no such file or folder (paths are relative to the folder the command runs in)")
    path = path.resolve()
    if path.is_file() and _is_archive(path):
        if path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise RefsError(f"{path.name} is larger than {MAX_ARCHIVE_BYTES // (1024 * 1024)} MB: a dataset, not a "
                            f"course's code or handouts; record it as material the library does not hold")
        found = _unpack(path.read_bytes(), _archive_stem(_free(path.name, taken)), alone)
        found.origin = str(path)
        return found
    if path.is_file():
        name = _free(path.name, taken)
        found = _Found(origin=str(path), fallback_title=path.stem)
        found.raw = [(name, path)]
        if not _is_page_view(name, beside):
            parsed = parse_file(path, name)
            _keep_local_pictures(parsed, path, name)
            found.take(parsed)
            found.raw = [parsed.raw or (name, path)]
        return found

    found = _Found(origin=str(path), fallback_title=path.name)
    prefix = "" if alone else _free(path.name, taken) + "/"
    files = _walk(path)
    inside = beside | {prefix + file.relative_to(path).as_posix() for file in files}
    for file in files:
        rel = prefix + file.relative_to(path).as_posix()
        if file.suffix.lower() not in SUPPORTED_SUFFIXES:
            found.ignored.append(rel)
            continue
        if _is_page_view(rel, inside):
            found.raw.append((rel, file))
            continue
        if _is_empty(file):
            found.skipped.append({"file": rel, "reason": "empty"})
            continue
        try:
            parsed = parse_file(file, rel)
            _keep_local_pictures(parsed, file, rel)
            found.documents += parsed.documents
            found.media += parsed.media
            found.raw.append(parsed.raw or (rel, file))
        except RefsError as exc:
            found.skipped.append({"file": rel, "reason": str(exc)})
    # A folder that describes itself in a README or index is named by it, not by its folder name.
    own = {prefix + name for name in ("readme.md", "index.md")}
    if described := next((doc for doc in found.documents if doc.path.lower() in own and doc.title), None):
        found.title = described.title
    return found


_ARCHIVE_ENDINGS = (".tar.gz", ".tgz", ".tar", ".gz", ".zip")


def _archive_stem(name: str) -> str:
    """An archive's name without its archive ending: hw1-sols.tar.gz is hw1-sols, data.db.gz is data.db."""
    lower = name.lower()
    ending = next((end for end in _ARCHIVE_ENDINGS if lower.endswith(end) and len(name) > len(end)), None)
    return name[:-len(ending)] if ending else Path(name).stem


def _is_archive(path: Path) -> bool:
    """A zip, tar or gzip by its name, or by its bytes when its name says nothing this tool reads (data.db.bin).

    A .docx, .pptx or .epub is a zip too, and is read as what it is."""
    suffix = path.suffix.lower()
    if suffix in ARCHIVE_SUFFIXES:
        return True
    if suffix in SUPPORTED_SUFFIXES:
        return False
    with path.open("rb") as file:
        return archive_kind(file.read(512)) is not None


def _safe_target(top: Path, member: str) -> Path | None:
    """Where an archive's member goes inside `top`, or None for a path that would leave it (`..`, absolute)."""
    parts = PurePosixPath(member.replace("\\", "/")).parts
    if not parts or parts[0] == "/" or ".." in parts or re.match(r"^[A-Za-z]:", parts[0]):
        return None
    target = (top / Path(*parts)).resolve()
    return target if target.is_relative_to(top.resolve()) else None


def _extract(data: bytes, top: Path, name: str) -> None:
    """Write an archive's files into `top`: a zip's, a tar's (gzipped or not), or the one file a .gz holds.

    What it is comes from its bytes, not its name. Links, devices and paths that would leave `top` are not written."""
    kind = archive_kind(data[:512])
    if kind == "gzip":
        inner = gunzip(data, MAX_UNPACKED_BYTES, name)
        if archive_kind(inner[:512]) != "tar":
            target = _safe_target(top, gzip_name(data) or name) or top / "file"
            target.write_bytes(inner)  # a lone gzipped file: read as whatever it holds
            return
        data, kind = inner, "tar"
    if kind == "tar":
        try:
            with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                total = 0
                for member in archive:
                    if not member.isfile():
                        continue  # folders are made as needed; links and devices are never written
                    target = _safe_target(top, member.name)
                    if target is None or "__MACOSX" in PurePosixPath(member.name).parts:
                        continue
                    total += member.size
                    if total > MAX_UNPACKED_BYTES:
                        raise RefsError(f"{name} unpacks to more than {MAX_UNPACKED_BYTES // (1024 * 1024)} MB: a "
                                        f"dataset, not a course's code or handouts; record it as material the library "
                                        f"does not hold")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.extractfile(member).read())
        except tarfile.TarError as exc:
            raise RefsError(f"{name} is not a readable tar archive ({exc})") from exc
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for member in archive.infolist():
                target = _safe_target(top, member.filename)
                if member.is_dir() or target is None:
                    continue  # never write outside the folder, whatever the archive says
                if "__MACOSX" in member.filename.split("/"):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(member))
    except zipfile.BadZipFile as exc:
        raise RefsError(f"{name} is not a readable zip, tar or gzip archive ({exc})") from exc


def _is_empty(file: Path) -> bool:
    """A file of a folder or archive with nothing in it, or only blank space: a starter file where a student writes
    a query, say. It is listed as skipped, not held as an empty text file."""
    size = file.stat().st_size
    if size > 4096:
        return False
    return not file.read_bytes().removeprefix(b"\xef\xbb\xbf").strip()


def _unpack(data: bytes, name: str, alone: bool) -> _Found:
    """An archive's readable files, added as a folder of that name is, read while unpacked."""
    found = _Found(origin=name, fallback_title=name, unpacked=True)
    prefix = "" if alone else f"{name}/"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        top = Path(folder)
        _extract(data, top, name)
        entries = [path for path in top.iterdir() if not path.name.startswith(".")]
        if len(entries) == 1 and entries[0].is_dir():
            top = entries[0]  # an archive that holds one folder: its contents are what matter
        files = _walk(top)
        for file in files:
            rel = prefix + file.relative_to(top).as_posix()
            if file.suffix.lower() not in SUPPORTED_SUFFIXES:
                found.ignored.append(rel)
                continue
            if _is_empty(file):
                found.skipped.append({"file": rel, "reason": "empty"})
                continue
            try:
                parsed = parse_file(file, rel)
                _keep_local_pictures(parsed, file, rel)
                found.documents += parsed.documents
                found.media += parsed.media
                found.raw.append(parsed.raw or (rel, file.read_bytes()))
            except RefsError as exc:
                found.skipped.append({"file": rel, "reason": str(exc)})
    return found


def _keep_local_pictures(parsed: Parsed, file: Path, rel: str) -> None:
    """A markdown or HTML file that shows pictures stored beside it (a design document's diagram), added alone or in
    a folder or zip: keep them under media/ and point its text at them, as a web page's pictures are kept. A picture
    that is not there keeps its link as written."""
    from urllib.parse import unquote as _unquote

    if file.suffix.lower() not in TEXT_SUFFIXES | HTML_SUFFIXES or len(parsed.documents) != 1:
        return

    def local(url: str) -> tuple[bytes, str] | None:
        path = Path(_unquote(urlparse(url).path))
        if urlparse(url).scheme != "file" or not path.is_file():
            return None
        ext = path.suffix.lower().lstrip(".")
        ext = "jpg" if ext == "jpeg" else ext
        data = path.read_bytes()
        return (data, ext) if ext in {"png", "jpg", "gif", "webp", "svg"} and len(data) <= MAX_IMAGE_BYTES else None

    keep_page_images(parsed, file.resolve().as_uri(), PurePosixPath(rel).with_suffix("").as_posix(), fetch=local)


def _keep_held_names(found: list[_Found], held_urls: dict[str, str], held_sources: dict[str, str]) -> None:
    """A web page read again with --replace keeps the name of the file that holds it, not one made from its title
    now: else a title that changed (or that is told apart now) would add a second file beside the first."""
    for each in found:
        if len(each.documents) != 1 or not each.documents[0].url or each.documents[0].url not in held_urls:
            continue
        doc = each.documents[0]
        old, new = doc.path.removesuffix(".md"), held_urls[doc.url].removesuffix(".md")
        if old == new:
            continue
        doc.path = f"{new}.md"
        source = held_sources.get(doc.url)
        if doc.source and source and len(each.raw) == 1:
            each.raw = [(source, each.raw[0][1])]  # the original read again replaces the one held
            doc.source = source
        elif doc.source and doc.source.startswith(old):
            doc.source = new + doc.source[len(old):]
            each.raw = [((new + rel[len(old):]) if rel.startswith(old) else rel, data) for rel, data in each.raw]
        each.media = [((new + rel[len(old):]) if rel.startswith(f"{old}/") else rel, data) for rel, data in each.media]
        doc.markdown = doc.markdown.replace(f"media/{old}/", f"media/{new}/")


# Headings that name a part of a page, never the page: not a title for it.
_SECTION_HEADINGS = {"problem to solve", "specification", "background", "introduction", "overview", "getting started",
                     "how to submit", "usage", "hints", "demo", "distribution code", "acknowledgements", "contents"}


def _distinct_titles(documents: list[Document], library: Library, into: str | None, replace: bool) -> None:
    """A page whose title another file of the reference already has (a site's pages often share the site's name as
    their title) takes the first heading of its own text instead, so each file is told apart by its title."""
    from course_copilot.refs.split import first_heading

    taken: set[str] = set()
    if into is not None:
        replaced = {doc.path for doc in documents} if replace else set()
        texts = library.ref_dir(into) / "text"
        for path in texts.rglob("*.md") if texts.is_dir() else []:
            rel = path.relative_to(texts).as_posix()
            if rel in replaced:
                continue
            title = frontmatter.split(path.read_text(encoding="utf-8"))[0].get("title")
            if isinstance(title, str):
                taken.add(title.strip().casefold())
    for doc in documents:
        title = (doc.title or "").strip()
        if title and title.casefold() in taken:
            heading = (first_heading(doc.markdown) or "").strip()
            if heading.casefold() in _SECTION_HEADINGS:
                heading = ""  # a section of the page, not its name: the address names it better
            if not heading and doc.url:
                last = [part for part in urlparse(doc.url).path.split("/") if part]
                heading = last[-1].replace("-", " ").replace("_", " ").title() if last else ""
            if heading and heading.casefold() not in taken:
                doc.title = heading
        if doc.title:
            taken.add(doc.title.strip().casefold())


def _drop_repeated_files(found: list[_Found], held: Path | None) -> None:
    """Keep a file reached twice once: one inside a zip that another source gives too (a PDF linked on its own and
    again in the code zip), or one the reference holds already (`held`, its raw/). The copy is listed as skipped with
    the file it repeats; its text, pictures and original are not added, so a search does not find the same page twice.
    Files given side by side are each kept, and web pages are left alone."""
    import hashlib

    def digest(data: Path | bytes) -> str:
        return hashlib.sha1(data if isinstance(data, bytes) else Path(data).read_bytes()).hexdigest()

    seen: dict[str, str] = {}
    if held is not None and held.is_dir():
        for path in held.rglob("*"):
            if path.is_file() and path.suffix.lower() not in HTML_SUFFIXES:
                seen.setdefault(digest(path), f"raw/{path.relative_to(held).as_posix()}")
    # Sources given directly first, so a zip's copy is the one left out, whatever order they came in.
    for each in sorted(found, key=lambda each: each.unpacked):
        repeated: set[str] = set()
        kept = []
        for rel, data in each.raw:
            if Path(rel).suffix.lower() in HTML_SUFFIXES:
                kept.append((rel, data))
                continue
            key = digest(data)
            if key in seen and (each.unpacked or seen[key].startswith("raw/")):
                repeated.add(rel)
                each.skipped.append({"file": rel, "reason": f"the same file as {seen[key]}: kept once"})
            else:
                seen.setdefault(key, rel)
                kept.append((rel, data))
        if repeated:
            each.raw = kept
            each.documents = [doc for doc in each.documents if doc.source not in repeated]
            each.media = [entry for entry in each.media if not any(entry[0].startswith(f"{rel}/") for rel in repeated)]


def add_reference(library: Library, sources: list[str], *, kind: str | None = None, title: str | None = None,
                  author: str | None = None, ref_id: str | None = None, replace: bool = False,
                  into: str | None = None, origin: str | None = None,
                  render_pages: bool = True, details: dict | None = None,
                  part_of: str | None = None, role: str | None = None, urls: dict[str, str] | None = None) -> dict:
    """Add files, folders and web pages as one new reference, or to the existing reference `into`.

    `urls` gives a local file the address it was downloaded from, recorded as if it had been fetched there.

    The single source `-` is text on standard input from a source this tool cannot read itself;
    `origin` then records where it came from (its url). How it was read is not recorded.
    """
    piped = bool(origin) or sources == ["-"]
    if piped:
        if not origin:
            raise RefsError("text written out from a source needs --origin: the URL it came from")
        if not origin.startswith(("http://", "https://")):
            raise RefsError("--origin is the http or https URL the text came from; say anything else about where "
                            "it is in the text itself")
        written = Path(sources[0])
        if len(sources) != 1 or (sources[0] != "-" and not (
                written.is_file() and written.suffix.lower() in (".md", ".markdown", ".txt"))):
            raise RefsError("--origin describes one text: pass `-` to read it from standard input, "
                            "or one markdown or text file")
    elif "-" in sources:
        raise RefsError("`-` reads one text from standard input; it cannot be mixed with other sources")
    if into is not None:
        if not library.has_files(into):
            raise RefsError(f"no reference with id '{into}'; `course refs list` shows what is in the library")
        library.writable(into)
        if library.show(into).get("link_only"):
            raise RefsError(f"'{into}' is a link-only reference: it holds notes on a source, not the source's files")

    _check_part_of(library, part_of, ref_id)
    if role is not None and not ROLE_PATTERN.match(role):
        raise RefsError(f"'{role}' is not a usable role; use lowercase words joined by hyphens, like problem-set")
    alone = len(sources) == 1 and into is None
    urls = dict(urls or {})
    unknown = sorted(set(urls) - set(sources))
    if unknown:
        raise RefsError(f"--source-url names {unknown[0]}, which is not one of the sources given")
    taken: set[str] = set()
    held_urls: dict[str, str] = {}
    held_sources: dict[str, str] = {}  # the original under raw/ that a held page was read from
    if into is not None:
        # New names stay clear of the files the reference has; a source it already holds is refused below.
        kept = library.ref_dir(into) / "raw"
        if not replace:
            taken |= {path.name.lower() for path in kept.rglob("*")} if kept.is_dir() else set()
            # A web page is named before its extension is added: its name must also stay clear of the stems of the
            # pages and text files held already, or a second page with the same title takes the first one's name.
            taken |= {path.name.lower().split(".", 1)[0] for path in kept.rglob("*")} if kept.is_dir() else set()
            texts = library.ref_dir(into) / "text"
            taken |= {path.relative_to(texts).as_posix().lower().removesuffix(".md")
                      for path in texts.rglob("*.md")} if texts.is_dir() else set()
        for text in (library.ref_dir(into) / "text").glob("*.md"):
            meta = frontmatter.split(text.read_text(encoding="utf-8"))[0] if text.is_file() else {}
            if url := url_of(meta):
                held_urls[url] = text.name
                if original := original_of(meta):
                    held_sources[url] = PurePosixPath(original).name
    # What each source will sit beside: the other files named in this command, and those already in the reference.
    beside = {Path(source).name for source in sources if "://" not in source}
    if into is not None:
        kept = library.ref_dir(into) / "raw"
        beside |= {path.relative_to(kept).as_posix() for path in kept.rglob("*") if path.is_file()} if kept.is_dir() else set()
    found: list[_Found] = []
    failed: list[dict] = []
    added_from: list[str] = []
    for source in sources:
        try:
            url = urls.get(source) or (source if "://" in source else None)
            if into is not None and not replace and url in held_urls:
                raise RefsError(f"'{into}' already holds {url} as text/{held_urls[url]}; pass --replace to read it again")
            each = (_piped(source, alone, taken, title, origin) if piped
                    else _gather(source, alone, taken, beside))
            if source in urls:  # downloaded by someone else: say where from, as a fetched source would
                each.origin = urls[source]
                for document in each.documents:
                    document.url = urls[source]
            found.append(each)
            added_from.append(source)
        except RefsError as exc:
            if len(sources) == 1:
                raise
            failed.append({"source": source, "reason": str(exc)})

    if into is not None and replace:
        _keep_held_names(found, held_urls, held_sources)
    _drop_repeated_files(found, library.ref_dir(into) / "raw" if into is not None and not replace else None)
    documents = [doc for each in found for doc in each.documents if doc.markdown.strip()]
    _distinct_titles(documents, library, into, replace)
    if role is not None:
        for doc in documents:
            doc.meta = {**(doc.meta or {}), "role": role}
    raw = [entry for each in found for entry in each.raw]
    media = [entry for each in found for entry in each.media]

    # A deck or Word file with no PDF beside it gets one made, where LibreOffice is there to make it.
    rendered, unseen = _render_page_views(raw, beside, render_pages)
    raw += rendered
    renderings = sorted(name for name, _ in raw if _is_page_view(name, beside | {entry for entry, _ in raw}))
    skipped = [entry for each in found for entry in each.skipped]
    # A file that converts to no text at all is not written: say so, rather than list it as added.
    skipped += [{"file": doc.source or doc.path, "reason": "no text after conversion"}
                for each in found for doc in each.documents if not doc.markdown.strip()]
    ignored = [name for each in found for name in each.ignored]
    if not documents and not (renderings and into is not None):
        if failed:
            raise RefsError("none of the sources could be added: " + "; ".join(entry["reason"] for entry in failed))
        detail = (f" ({len(skipped)} files could not be read, {len(ignored)} were unsupported types)"
                  if skipped or ignored else "")
        if 0 < len(skipped) <= 3:  # say why, when there are few enough reasons to read
            detail += ": " + "; ".join(entry["reason"] for entry in skipped)
        raise RefsError(f"{sources[0]}: found no text to add{detail}")

    if into is not None:
        ref_id = into
        clashes = sorted(library.text_files(into) & {doc.path for doc in documents})
        if clashes and not replace:
            raise RefsError(
                f"'{into}' already has {', '.join(f'text/{path}' for path in clashes)}; "
                f"pass --replace to overwrite, or leave that source out"
            )
        library.add_files(into, documents, raw, media)
        folder = library.ref_dir(into)
        shown = library.show(into)
        kind, title = shown["kind"], shown["title"]
    else:
        first = found[0]
        title = title or first.title or first.fallback_title
        ref_id = _claim_id(library, ref_id, title, kind, replace, part_of)
        _check_book(library, kind, ref_id, first.origin if "://" in first.origin else None, details or {}, part_of)
        meta = {"id": ref_id, "kind": kind, "title": title}
        if author or first.author:
            meta["author"] = author or first.author
        if "://" in first.origin:  # where it is online; a path on this computer means nothing to anyone else
            meta["url"] = first.origin
        meta["added"] = _now()
        if part_of:
            meta["part_of"] = part_of
        meta.update(details or {})
        folder = library.write(meta, documents, raw, media)

    # Pictures read before they were kept as PNG or JPG (a JPEG 2000 the file added again now gives as PNG).
    converted = convert_media(library.ref_dir(ref_id))
    slim = slim_media(library.ref_dir(ref_id))  # one copy of each picture, none oversized
    # The pages' own links to addresses the library holds now lead to its copies.
    pointed = library.point_links_home(ref_id)
    result = {
        "ref": ref_id,
        "kind": kind,
        "title": title,
        "path": str(folder),
        "documents": len(documents),
        "sections": library.index(ref_id),
        "skipped": skipped,
        "ignored_files": len(ignored),
        # Which text files each source became, so its role can be given to exactly those.
        "sources": [{"source": source, "files": [doc.path for doc in each.documents if doc.markdown.strip()]}
                    for source, each in zip(added_from, found)],
    }
    if ignored:
        # Named so that something expected, such as a video or a Word file, is not silently missing.
        result["ignored"] = ignored[:IGNORED_SHOWN]
    if into is not None:
        result["added"] = [str(folder / "text" / doc.path) for doc in documents]
    if failed:
        result["failed_sources"] = failed  # the others were added; these were not
    if pointed:
        result["links_to_held_copies"] = pointed
    if converted["converted"]:
        result["figures_converted"] = converted["converted"]
    if slim["merged"] or slim["shrunk"]:
        result["figures_slimmed"] = {"copies_merged": len(slim["merged"]), "shrunk": len(slim["shrunk"]),
                                     "saved_mb": slim["saved_mb"]}
        if slim.get("descriptions_dropped"):
            result["figures_slimmed"]["descriptions_dropped"] = slim["descriptions_dropped"]
    if unviewable := unviewable_media(library.ref_dir(ref_id)):
        result["figures_not_png_or_jpg"] = unviewable  # no converter here reads them; `course refs check` reports them
    if library.links_lost:
        # Links someone put around words (`course refs link-text`) that the new text no longer has once: gone.
        result["links_lost"] = library.links_lost
    if renderings:
        result["page_views"] = renderings  # results from the matching deck or document can now show the page itself
    if unseen:
        result["no_page_view"] = unseen  # their text and pictures are in; how their pages look is not
    if figures := library.figure_count(ref_id):
        # Findable at once by the text around them; `course refs search "<words>" --figures`.
        result["figures"] = figures
    return result


def _read(path: Path, what: str) -> str:
    """The text of a notes or transcript file. `-` reads it from standard input."""
    if str(path) == "-":
        text = frontmatter.read_stdin()
        if not text.strip():
            raise RefsError(f"no {what} arrived on standard input")
        return text
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise RefsError(f"cannot read {path}: {exc}") from exc
    if not text.strip():
        raise RefsError(f"the {what} file {path} is empty")
    return text


def _notes_body(file: Path) -> str:
    text = _read(file, "notes")
    try:
        return frontmatter.split(text)[1]
    except ValueError:
        return text


def _transcript_document(file: Path, url: str, title: str) -> Document:
    markdown = transcripts.to_markdown(_read(file, "transcript"), url, f"Transcript of {title}")
    return Document("transcript.md", markdown, title=f"Transcript of {title}", source=url)


def link_reference(library: Library, url: str, *, kind: str, title: str, author: str | None = None,
                   ref_id: str | None = None, based_on: str | None = None, notes: Path | None = None,
                   transcript: Path | None = None, replace: bool = False,
                   details: dict | None = None, part_of: str | None = None) -> dict:
    """Add a source that stays where it is hosted: nothing is fetched or stored, only text about it."""
    if not url.startswith(("http://", "https://")):
        raise RefsError("a linked reference needs an http or https URL; add local files with `course refs add`")
    if notes is None:
        body = NOTES_TEMPLATE.format(title=title)
    else:
        if not based_on:
            raise RefsError("--notes needs --based-on, to record what the notes were written from")
        if transcript is not None and str(notes) == str(transcript) == "-":
            raise RefsError("only one of --notes and --transcript can be read from standard input")
        body = _notes_body(notes)
    documents = [] if transcript is None else [_transcript_document(transcript, url, title)]

    ref_id = _claim_id(library, ref_id, title, kind, replace, part_of)
    meta = {"id": ref_id, "kind": kind, "title": title}
    if author:
        meta["author"] = author
    _check_part_of(library, part_of, ref_id)
    _check_book(library, kind, ref_id, url, details or {}, part_of)
    meta.update(url=url, added=_now(), link_only=True)
    if part_of:
        meta["part_of"] = part_of
    meta.update(details or {})

    folder = library.write(meta, documents, raw=[], context=body, based_on=based_on)
    context = folder / "context.md"
    result = {
        "ref": ref_id,
        "kind": kind,
        "title": title,
        "path": str(folder),
        "context": str(context),
        "notes": str(context),  # the name earlier versions gave it
        "sections": library.index(ref_id),
        "link_only": True,
    }
    if transcript is not None:
        result["transcript"] = str(folder / "text" / "transcript.md")
    if notes is None:
        result["next_step"] = (f"Write the notes and add them with `course refs notes {ref_id} <file or -> "
                               f"--based-on <{'|'.join(BASES)}>`. Until then only the transcript, if any, is searchable.")
    return result


def add_notes(library: Library, ref_id: str, file: Path, based_on: str) -> dict:
    """Add or replace a reference's notes: a summary and outline written from `based_on`."""
    if not library.has_files(ref_id):
        raise RefsError(f"no reference with id '{ref_id}'; `course refs list` shows what is in the library")
    library.writable(ref_id)
    meta = library.show(ref_id)
    path = library.write_context(ref_id, _notes_body(file), based_on)
    return {"ref": ref_id, "context": str(path), "notes": str(path), "based_on": based_on,
            "sections": library.index(ref_id)}


def add_style(library: Library, ref_id: str, file: Path, based_on: str, title: str | None = None) -> dict:
    """Add or replace a reference's style.md: how the course is taught, beside its context.md."""
    if not library.has_files(ref_id):
        raise RefsError(f"no reference with id '{ref_id}'; `course refs list` shows what is in the library")
    if not based_on:
        raise RefsError("--based-on is required: say what the style is written from")
    path = library.write_style(ref_id, _notes_body(file), based_on, title)
    return {"ref": ref_id, "style": str(path), "based_on": based_on, "sections": library.index(ref_id)}


def write_text(library: Library, ref_id: str, file: Path, *, name: str, title: str, based_on: str,
               role: str | None = None, url: str | None = None, details: dict | None = None) -> dict:
    """Add or replace a text file of our own writing in a reference, such as a record of material it cannot hold."""
    if not library.has_files(ref_id):
        raise RefsError(f"no reference with id '{ref_id}'; `course refs list` shows what is in the library")
    folder_name, _, file_name = name.rpartition("/")
    if folder_name and (not re.fullmatch(r"[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)*", folder_name, re.IGNORECASE)
                        or not (library.ref_dir(ref_id) / "text" / folder_name).is_dir()):
        raise RefsError(f"'{name}': a file of our own goes at the top of text/ or in a folder it already has "
                        f"(a packet's README.md: <folder>/README.md)")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*\.md|README\.md", file_name) or name in ("context.md", "notes.md", "transcript.md", "style.md"):
        raise RefsError(f"'{name}' cannot be used: name the file in lowercase letters, digits, '.', '_' and '-', "
                        f"ending in .md, and not context.md, notes.md, transcript.md or style.md (a reference's "
                        f"teaching style is written beside its context with `course refs style`)")
    library.writable(ref_id)
    fields = dict(details or {})
    if role:
        fields["role"] = role
    document = Document(name, _notes_body(file), title=title, content="described", based_on=based_on, url=url,
                        meta=fields)
    path = library.add_document(ref_id, document)
    return {"ref": ref_id, "file": name, "path": str(path), "sections": library.index(ref_id)}


def drop_text(library: Library, ref_id: str, name: str, source: bool = False) -> dict:
    """Take away a text file of our own writing (written with `write`), such as a record of material the library
    could not hold that it now holds. With `source`, a file made from the source instead (a second copy of a PDF, a
    lecture's transcript held by its video), with its original and pictures; refused while anything links to it."""
    from course_copilot import frontmatter
    from course_copilot.refs.store import TEXT_DIR, write_index

    if not library.has_files(ref_id):
        raise RefsError(f"no reference with id '{ref_id}'; `course refs list` shows what is in the library")
    folder = library.writable(ref_id)
    rel = name.removeprefix(f"{TEXT_DIR}/")
    path = folder / TEXT_DIR / rel
    if path.suffix != ".md" or not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
        raise RefsError(f"'{name}' is not a text file of '{ref_id}'")
    meta = frontmatter.split(path.read_text(encoding="utf-8"))[0]
    ours = not original_of(meta) and meta.get("content") == "described"
    if not source and not ours:
        raise RefsError(f"'{name}' was made from the source, not written with `course refs write`: it stays; to "
                        f"take a source's file away, pass --source")
    if source and ours:
        raise RefsError(f"'{name}' is our own writing: drop it without --source")
    removed = []
    if source:
        from course_copilot.refs.store import TOP_FILES, unlink_to

        pointing = [entry for entry in library.links(ref_id, None).get("linked_from", []) + _links_to(library, ref_id, rel)
                    if entry.get("to", {}).get("file") == rel and entry.get("from", {}).get("file") != rel]
        # A link on one of the source's own pages (a week page's "Transcript", pointed at the held copy) goes back to
        # the address the dropped file came from; only our own writing has to be pointed elsewhere first.
        url = meta.get("url") if isinstance(meta.get("url"), str) else None
        restored = set()
        for entry in pointing:
            page = entry["from"]["file"]
            if entry["from"].get("ref", ref_id) != ref_id or page in TOP_FILES or not url:
                continue
            page_path = folder / TEXT_DIR / page
            page_meta = frontmatter.split(page_path.read_text(encoding="utf-8"))[0] if page_path.is_file() else {}
            if page_meta.get("content") == "extracted":
                text = page_path.read_text(encoding="utf-8")
                page_path.write_text(unlink_to(text, f"{TEXT_DIR}/{page}", f"{TEXT_DIR}/{rel}", url), encoding="utf-8",
                                     newline="\n")
                restored.add(page)
        pointing = [entry for entry in pointing if entry["from"]["file"] not in restored
                    or entry["from"].get("ref", ref_id) != ref_id]
        if restored:
            removed.extend(f"link in text/{page} now leads to {url}" for page in sorted(restored))
        if pointing:
            where = sorted({f"{e['from'].get('ref', ref_id)}/{e['from']['file']}" for e in pointing})
            raise RefsError(f"text/{rel} is linked from {', '.join(where)}: point those links elsewhere first "
                            f"(course refs links {ref_id} {rel} shows them)")
        original = (path.parent / original_of(meta)).resolve() if original_of(meta) else None
        if original is not None and original.is_file() and original.is_relative_to((folder / "raw").resolve()):
            pictures = folder / "media" / original.relative_to((folder / "raw").resolve()).as_posix()
            original.unlink()
            drop_pages(folder, original.relative_to((folder / "raw").resolve()).as_posix())
            removed.append(f"raw/{original.relative_to((folder / 'raw').resolve()).as_posix()}")
            if pictures.is_dir():
                import shutil
                shutil.rmtree(pictures)
                removed.append(f"media/{pictures.relative_to(folder / 'media').as_posix()}/")
    path.unlink()
    write_index(folder)
    return {"ref": ref_id, "dropped": f"{TEXT_DIR}/{rel}", **({"removed": removed} if removed else {}),
            "sections": library.index(ref_id)}


def _links_to(library: Library, ref_id: str, rel: str) -> list[dict]:
    """Links into one text file of a reference, from it and from other references (as `links` gives them)."""
    return library.links(ref_id, rel).get("linked_from", [])


def add_transcript(library: Library, ref_id: str, file: Path, name: str | None = None, url: str | None = None,
                   title: str | None = None) -> dict:
    """Add or replace the transcript of a reference that is already in the library. With `name`, the transcript is a
    lecture video of the reference (a course), held as one text file of its own: role `video`, the recording's
    address as its `url`, the transcript in sections by start time, an outline written above them later with
    `course refs summarize`."""
    if not library.has_files(ref_id):
        raise RefsError(f"no reference with id '{ref_id}'; `course refs list` shows what is in the library")
    library.writable(ref_id)
    if name is not None:
        name = name.strip().strip("/")
        if not name.endswith(".md") or name.endswith(".pdf.md") or "\\" in name or ".." in name.split("/"):
            raise RefsError(f"'{name}' is not a usable name: give a name under text/ ending in .md, such as "
                            f"lecture-0-video.md")
        if not url or not url.startswith(("http://", "https://")):
            raise RefsError("a lecture video's transcript needs --url, the address of the recording")
        if not title or not title.strip():
            raise RefsError("a lecture video's transcript needs --title, such as \"Lecture 0: Querying\"")
        title = title.strip()
        markdown = transcripts.to_markdown(_read(file, "transcript"), url, title)
        if not re.search(r"^## \d{1,2}:\d{2}", markdown, re.MULTILINE):
            raise RefsError("the transcript has no timestamps: give captions (SRT or WebVTT) or lines starting with "
                            "a time, so each part can be linked")
        path = library.add_document(ref_id, Document(name, markdown, title=title, url=url,
                                                     meta={"role": VIDEO_ROLE}))
        return {"ref": ref_id, "file": name, "transcript": str(path), "role": VIDEO_ROLE,
                "sections": library.index(ref_id),
                "next_step": f"Write its outline above the transcript with `course refs summarize {ref_id} {name} "
                             f"<outline>`."}
    meta = library.show(ref_id) if library.exists(ref_id) else None
    if meta is None:
        library.index(ref_id)
        meta = library.show(ref_id)
    path = library.add_document(ref_id, _transcript_document(file, meta.get("url") or "", meta["title"]))
    return {"ref": ref_id, "transcript": str(path), "sections": library.index(ref_id)}
