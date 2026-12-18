"""Convert a source file or web page to markdown. Heavy libraries are imported only when used."""

import hashlib
import json
import math
import posixpath
import re
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree

from course_copilot import frontmatter
from course_copilot.markdown import fenced_lines, link_target
from course_copilot.refs import RefsError, glyphs, images, pages as page_text
from course_copilot.refs.split import first_heading
from course_copilot.refs.store import MIN_FIGURE_BYTES, Document

TEXT_SUFFIXES = {".md", ".markdown", ".txt"}
HTML_SUFFIXES = {".html", ".htm"}
# Code and small data files a course hands out (starter code, schemas, sample data), kept as a code block.
CODE_LANGUAGES = {".sql": "sql", ".java": "java", ".py": "python", ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp",
                  ".hpp": "cpp", ".js": "javascript", ".ts": "typescript", ".r": "r", ".rb": "ruby", ".go": "go",
                  ".rs": "rust", ".scala": "scala", ".sh": "bash", ".csv": "csv", ".tsv": "tsv", ".json": "json",
                  ".xml": "xml", ".yaml": "yaml", ".yml": "yaml"}
MAX_CODE_BYTES = 200_000  # beyond this a data file is a dataset, not text worth reading
DATABASE_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".duckdb"}  # read when the bytes are SQLite's; named otherwise
SUPPORTED_SUFFIXES = (TEXT_SUFFIXES | HTML_SUFFIXES | {".pdf", ".epub", ".pptx", ".docx", ".ipynb"} | DATABASE_SUFFIXES
                      | set(CODE_LANGUAGES))
# Fetched and unpacked, then added as a folder is: an archive of a course's code or handouts.
ARCHIVE_SUFFIXES = {".zip", ".tar", ".gz", ".tgz"}
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_UNPACKED_BYTES = 4 * MAX_ARCHIVE_BYTES  # what a tar or gzip may unpack to, so a small one cannot fill the disk

MAX_PAGE_BYTES = 20 * 1024 * 1024
MAX_FILE_BYTES = 200 * 1024 * 1024
_CONTENT_TYPES = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "application/pdf": ".pdf",
    "application/epub+zip": ".epub",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/markdown": ".md",
    "text/x-markdown": ".md",
    "text/plain": ".txt",
    "text/csv": ".csv",
    "application/sql": ".sql",
    "text/x-sql": ".sql",
    "text/x-java-source": ".java",
    "text/x-java": ".java",
    "text/x-python": ".py",
    "application/json": ".json",
    "application/x-ipynb+json": ".ipynb",
    "application/zip": ".zip",
    "application/vnd.sqlite3": ".db",
    "application/x-sqlite3": ".db",
    "application/gzip": ".gz",
    "application/x-gzip": ".gz",
    "application/x-tar": ".tar",
    "application/x-gtar": ".tar",
    "application/x-compressed-tar": ".tgz",
    "application/x-zip-compressed": ".zip",
}
_VAGUE_TYPES = ("text/plain", "application/octet-stream", "binary/octet-stream")
MEDIA_HELP = (
    "{url} is a video or audio recording, so its page holds no text worth keeping. Add it as a link instead: "
    '`course refs link "{url}" --kind video --title "<title>"`, with `--transcript <file>` if you have one.'
)
_EPUB_NS = {
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
}


MAX_PAGE_IMAGES = 40
MAX_IMAGE_BYTES = 10 * 1024 * 1024
_IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp",
                "image/svg+xml": "svg"}
_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*(?:<([^>]+)>|([^)\s]+))[^)]*\)")
_HEADING_LINE = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t#]*$", re.MULTILINE)


class _Pictures:
    """Collects a source's pictures, saving each once: a logo on every slide is one picture, not forty."""

    def __init__(self, base: str) -> None:
        self.base = base  # the start of a link from the text file to media/
        self.media: list[tuple[str, bytes]] = []
        self._saved: dict[str, str] = {}
        self._linked: set[str] = set()

    def add(self, name: str, data: bytes) -> str:
        """Keep a picture and return the name it is saved under, which is an earlier one's if it is a repeat.

        It is kept as a PNG or JPG: one already is stays as it is, anything else becomes a PNG.
        """
        digest = hashlib.sha1(data).hexdigest()
        if digest not in self._saved:
            name, data = images.viewable(name, data)
            self._saved[digest] = name
            self.media.append((name, data))
        return self._saved[digest]

    def line(self, name: str, data: bytes) -> str | None:
        """The picture as a line of the page that shows it, the first time it is shown; icons and repeats are left out.

        Its alt text is empty until someone has looked at the picture and described it.
        """
        name = self.add(name, data)
        if len(data) < MIN_FIGURE_BYTES or name in self._linked:
            return None
        self._linked.add(name)
        return f"![]({link_target(self.base + name)})"


@dataclass
class Parsed:
    documents: list[Document] = field(default_factory=list)
    title: str | None = None
    author: str | None = None
    media: list[tuple[str, bytes]] = field(default_factory=list)  # pictures to keep under media/
    # What raw/ keeps in place of the original, when the text holds only part of it: what is held, not the whole.
    raw: tuple[str, bytes] | None = None


def doc_path(rel: str) -> str:
    """Where a source file's markdown goes under text/."""
    return rel if rel.lower().endswith(".md") else f"{rel}.md"


def _page_title(title: str | None) -> str | None:
    """A page's own title, without the site and section names a browser tab adds: "Syllabus | Stats | MIT" is "Syllabus"."""
    if not title or " | " not in title:
        return title
    first = title.split(" | ", 1)[0].strip()
    return first if re.search(r"\w", first) else title


def _clean(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def media_link(rel: str, media_base: str | None) -> str:
    """The start of a link from a text file to its pictures: by default, up out of text/ and into media/."""
    return media_base if media_base is not None else "../" * len(Path(doc_path(rel)).parts) + "media/"


def parse_file(path: Path, rel: str, media_base: str | None = None) -> Parsed:
    """Convert one local file. `rel` is its path inside the reference.

    `media_base` replaces the start of the links to any pictures pulled out of the file,
    for a caller that keeps them somewhere other than the library's media/ folder.
    """
    parsed = _parse_any(path, rel, media_base)
    for document in parsed.documents:
        document.markdown = glyphs.plain_math(document.markdown)
    return parsed


def _parse_any(path: Path, rel: str, media_base: str | None) -> Parsed:
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return _parse_text(path.read_text(encoding="utf-8", errors="replace"), rel, suffix)
    if suffix in HTML_SUFFIXES:
        html = path.read_text(encoding="utf-8", errors="replace")
        if _TEMPLATE.search(html):
            return _parse_code(path, rel, suffix)  # a page template is code: read as a web page, its code is lost
        return _parse_html(html, rel)
    if suffix in CODE_LANGUAGES:
        return _parse_code(path, rel, suffix)
    if suffix == ".pdf":
        return _parse_pdf(path, rel, media_base)
    if suffix == ".epub":
        return _parse_epub(path, rel)
    if suffix == ".pptx":
        return _parse_pptx(path, rel, media_base)
    if suffix == ".docx":
        return _parse_docx(path, rel, media_base)
    if suffix == ".ipynb":
        return _parse_notebook(path, rel, media_base)
    with path.open("rb") as file:
        head = file.read(64)
    if head.startswith(_SQLITE_MAGIC):
        return _parse_sqlite(path, rel)
    if what := binary_kind(head):
        raise RefsError(f"{path.name} is {what}, which nothing here can read as text; describe it in the reference's "
                        f"notes or record it as material the library does not hold")
    if suffix in DATABASE_SUFFIXES:
        raise RefsError(f"{path.name} is not a SQLite database, whatever its name says, nor a kind of database this "
                        f"tool can name; record it as material the library does not hold")
    if instead := unconvertible(path.name):
        raise RefsError(f"{path.name} is {instead}")
    raise RefsError(f"{path.name}: unsupported file type (supported: {', '.join(sorted(SUPPORTED_SUFFIXES))})")


# ---- databases -------------------------------------------------------------------------
# Written as the library's workflow script hold_large.py writes them, so a database read either way reads the same.

_SQLITE_MAGIC = b"SQLite format 3\x00"
DATABASE_TEXT_BYTES = MAX_CODE_BYTES  # a database whose SQL would be longer is held as its schema and first rows
DATABASE_ROWS = (200, 100, 50, 25)  # rows of each table to hold, the most that keeps the SQL within the limit


def binary_kind(head: bytes) -> str | None:
    """What a binary file nothing here reads is, told by its first bytes, to name it when refusing it."""
    if head[8:12] == b"DUCK":
        return "a DuckDB database"
    if head.startswith(b"PAR1"):
        return "a Parquet file"
    if head.startswith(b"\x89HDF\r\n"):
        return "an HDF5 file"
    return None


def _sql_value(value: object) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    if isinstance(value, (bytes, bytearray)):
        return f"X'{bytes(value).hex()}'"
    return repr(value)


def _parse_sqlite(path: Path, rel: str) -> Parsed:
    """A SQLite database as SQL, opened read-only: whole when that is short, otherwise every table's CREATE statement,
    row count and first rows, then its indexes, views and triggers, so the schema is whole even when the rows are cut.
    The first line, and `held` in the metadata block, say which."""
    import sqlite3
    from contextlib import closing

    name = Path(rel).name
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            text = held = None
            if path.stat().st_size <= DATABASE_TEXT_BYTES:  # a larger database is not dumped whole only to be cut
                text = "\n".join([f"-- {name}, whole, written out as SQL with sqlite3's iterdump.", ""]
                                  + list(db.iterdump())) + "\n"
                held = "whole"
            if text is None or len(text.encode()) > DATABASE_TEXT_BYTES:
                tables = db.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND sql IS NOT NULL "
                                    "AND name NOT LIKE 'sqlite_%' ORDER BY rowid").fetchall()
                counts = {table: db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] for table, _ in tables}
                others = [sql for (sql,) in db.execute("SELECT sql FROM sqlite_master WHERE type IN "
                                                       "('index', 'view', 'trigger') AND sql IS NOT NULL ORDER BY rowid")]
                total = sum(counts.values())
                for rows in DATABASE_ROWS:
                    held = f"schema and first {rows} rows of each table, of {total:,} rows"
                    lines = [f"-- {name}: its {held}.", ""]
                    for table, sql in tables:
                        lines.append(sql + ";")
                        lines.append(f"-- {table}: {counts[table]:,} rows; the first {min(rows, counts[table])}:")
                        for row in db.execute(f'SELECT * FROM "{table}" LIMIT {rows}'):
                            lines.append(f'INSERT INTO "{table}" VALUES({", ".join(map(_sql_value, row))});')
                        lines.append("")
                    lines += [sql + ";" for sql in others]
                    text = "\n".join(lines) + "\n"
                    if len(text.encode()) <= DATABASE_TEXT_BYTES:
                        break
    except sqlite3.Error as exc:
        raise RefsError(f"{path.name}: cannot read this SQLite database ({exc})") from exc
    parsed = _fenced(text, rel, "sql")
    parsed.documents[0].meta = {"held": held}
    if held != "whole":
        # A database cut to a sample cannot be rebuilt byte for byte, so raw/ keeps the SQL that was held.
        parsed.raw = (f"{rel}.sql", text.encode("utf-8"))
        parsed.documents[0].source = parsed.raw[0]
    return parsed


# ---- Jupyter notebooks ----------------------------------------------------------------
# Written as the library's workflow script nb2md.py writes them, so a notebook read either way reads the same; the
# one difference is that pictures it can keep are kept under media/ instead of only being named.

NOTEBOOK_OUTPUT_LINES = 40  # an output longer than this is cut, with a note of how much was left out
_NOTEBOOK_PICTURE = re.compile(r"!\[([^\]]*)\]\((attachment:[^)]*|data:image/[^)]*|embedded image omitted)\)")
_NOTEBOOK_HTML_PICTURE = re.compile(r"<img[^>]*src=\"(data:image/[^\"]*)\"[^>]*>", re.IGNORECASE)
_PICTURE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif"}


def _cell_text(value: object) -> str:
    return "".join(value) if isinstance(value, list) else (value or "")


def _fence(body: str, language: str = "") -> str:
    body = body.rstrip("\n")
    fence = "```"
    while fence in body:
        fence += "`"
    return f"{fence}{language}\n{body}\n{fence}"


def _cut_output(body: str) -> str:
    lines = body.rstrip("\n").split("\n")
    if len(lines) <= NOTEBOOK_OUTPUT_LINES:
        return "\n".join(lines)
    return ("\n".join(lines[:NOTEBOOK_OUTPUT_LINES])
            + f"\n… ({len(lines) - NOTEBOOK_OUTPUT_LINES} more lines of output)")


def _cell_language(source: str, default: str) -> str:
    first = source.lstrip().split("\n", 1)[0]
    if first.startswith(("%%sql", "%sql")):
        return "sql"
    if first.startswith("%%bash"):
        return "bash"
    return default


def _parse_notebook(path: Path, rel: str, media_base: str | None) -> Parsed:
    """A Jupyter notebook: text cells as markdown, code fenced in the kernel's language (`%%sql` cells as sql),
    outputs as text cut at NOTEBOOK_OUTPUT_LINES lines, and its pictures kept under media/ where they can be."""
    import base64
    import binascii
    import json

    try:
        notebook = json.loads(path.read_text(encoding="utf-8"))
        cells = notebook.get("cells", [])
        metadata = notebook.get("metadata") or {}
    except (ValueError, AttributeError) as exc:
        raise RefsError(f"{path.name}: not a readable Jupyter notebook ({exc})") from exc
    if not isinstance(cells, list):
        raise RefsError(f"{path.name}: not a readable Jupyter notebook (it has no list of cells)")
    language = ((metadata.get("kernelspec") or {}).get("language")
                or (metadata.get("language_info") or {}).get("name") or "python")
    pictures = _Pictures(media_link(rel, media_base))

    def keep(data: bytes, ext: str) -> str | None:
        """The link to a picture kept under media/, or None if it is not one that can be kept as it is or as PNG."""
        name = f"{rel}/image-{len(pictures.media) + 1}.{ext}"
        if not images.is_viewable(*images.viewable(name, data)):
            return None  # a drawing (SVG) or a type nothing here can read: named in the text instead
        return link_target(pictures.base + pictures.add(name, data))

    def data_uri(uri: str) -> str | None:
        match = re.match(r"data:(image/[\w.+-]+);base64,(.*)", uri, re.DOTALL)
        if not match:
            return None
        try:
            data = base64.b64decode(match.group(2), validate=False)
        except (binascii.Error, ValueError):
            return None
        return keep(data, _PICTURE_TYPES.get(match.group(1), match.group(1).split("/")[1].split("+")[0]))

    def markdown_cell(cell: dict) -> str:
        attachments = cell.get("attachments") or {}

        def picture(match: re.Match) -> str:
            alt, target = match.group(1), match.group(2)
            kept = None
            if target.startswith("data:"):
                kept = data_uri(target)
            elif target.startswith("attachment:"):
                bundle = attachments.get(unquote(target[len("attachment:"):])) or {}
                mime = next((m for m in _PICTURE_TYPES if m in bundle), next(iter(bundle), None))
                if mime and mime.startswith("image/"):
                    kept = data_uri(f"data:{mime};base64,{_cell_text(bundle[mime])}")
            if kept:
                return f"![{alt}]({kept})"
            return f"(a picture embedded in the notebook{', ' + alt if alt else ''}, is not kept)"

        def html_picture(match: re.Match) -> str:
            kept = data_uri(match.group(1))
            return f"![]({kept})" if kept else "(a picture embedded in the notebook is not kept)"

        text = _NOTEBOOK_PICTURE.sub(picture, _cell_text(cell.get("source")))
        return _NOTEBOOK_HTML_PICTURE.sub(html_picture, text).strip("\n")

    def outputs(cell: dict) -> str:
        parts: list[str] = []
        shown: list[str] = []
        for output in cell.get("outputs") or []:
            kind = output.get("output_type")
            if kind == "stream":
                parts.append(_cut_output(_cell_text(output.get("text"))))
            elif kind in ("execute_result", "display_data"):
                data = output.get("data") or {}
                mime = next((m for m in _PICTURE_TYPES if m in data), None)
                kept = data_uri(f"data:{mime};base64,{_cell_text(data[mime])}") if mime else None
                if kept:
                    shown.append(f"![]({kept})")  # its text/plain is only "<Figure size 640x480 with 1 Axes>"
                elif "text/plain" in data:
                    parts.append(_cut_output(_cell_text(data["text/plain"])))
                elif any(key.startswith("image/") for key in data):
                    parts.append("(a picture output is not kept)")
                elif "text/html" in data:
                    parts.append("(an HTML output is not kept)")
            elif kind == "error":
                parts.append(f"{output.get('ename', 'Error')}: {output.get('evalue', '')}")
        parts = [part for part in parts if part.strip()]
        blocks = ([_fence("\n".join(parts), "text")] if parts else []) + shown
        return "Output:\n\n" + "\n\n".join(blocks) if blocks else ""

    blocks: list[str] = []
    for cell in cells:
        if not isinstance(cell, dict):
            continue
        source = _cell_text(cell.get("source"))
        kind = cell.get("cell_type")
        if kind == "markdown":
            if (text := markdown_cell(cell)).strip():
                blocks.append(text)
        elif kind == "code":
            if source.strip():
                blocks.append(_fence(source, _cell_language(source, language)))
            if output := outputs(cell):
                blocks.append(output)
        elif kind == "raw" and source.strip():
            blocks.append(_fence(source))
    markdown = "\n\n".join(blocks) + "\n"
    title = first_heading(markdown) or Path(rel).name
    return Parsed([Document(doc_path(rel), markdown, title=title, source=rel)], title=title, media=pictures.media)


# A page template (JTE, Jinja, Thymeleaf, JSP, ERB, Handlebars, Go templates): HTML with code in it.
_TEMPLATE = re.compile(r"^@(?:import|param)\b|\{\{.*?\}\}|\{%.*?%\}|<%.*?%>|\bth:[a-z]+=|\$\{[^}\n]+\}",
                       re.MULTILINE)  # one line at a time: an ordinary page's braces far apart are not a template


def _parse_code(path: Path, rel: str, suffix: str) -> Parsed:
    """A code or small data file as one fenced block in its language, under its file name."""
    size = path.stat().st_size
    if size > MAX_CODE_BYTES and suffix in (".csv", ".tsv"):
        return _sample_table(path, rel, suffix)
    if size > MAX_CODE_BYTES:
        raise RefsError(f"{path.name} is {size // 1000} KB, more than {MAX_CODE_BYTES // 1000} KB: a dataset or generated "
                        f"file rather than text worth searching; record it as material the library does not hold")
    return _fenced(path.read_text(encoding="utf-8", errors="replace"), rel, CODE_LANGUAGES.get(suffix, suffix.lstrip(".")))


TABLE_ROWS = 200  # a CSV or TSV too long to hold whole is held as its header and this many rows, as hold_large.py does


def _sample_table(path: Path, rel: str, suffix: str) -> Parsed:
    """A CSV or TSV too long to hold whole: its header and first TABLE_ROWS rows, saying how many the whole file has.

    Rows are lines, as hold_large.py counts them."""
    held: list[str] = []
    rows = 0
    with path.open(encoding="utf-8", errors="replace", newline="") as file:
        for rows, line in enumerate(file):
            if rows <= TABLE_ROWS:
                held.append(line.rstrip("\r\n"))
    note = f"header and first {min(TABLE_ROWS, rows)} of {rows:,} rows"
    parsed = _fenced("\n".join(held), rel, CODE_LANGUAGES[suffix])
    document = parsed.documents[0]
    heading, rest = document.markdown.split("\n\n", 1)
    document.markdown = f"{heading}\n\nThis file holds its {note}.\n\n{rest}"
    document.meta = {"held": note}
    # raw/ keeps the rows held, under the file's own name: the rest are a gap, which `held` records.
    parsed.raw = (rel, ("\n".join(held) + "\n").encode("utf-8"))
    return parsed


# A line of a script rather than prose: a SQL statement or clause, a comment, a SQLite dot-command, a brace or a
# statement's end. A .txt whose lines are mostly these is a script a server sent as text (a lecture's demo).
_SCRIPT_LINE = re.compile(r"^\s*(--|//|#!|\.[a-z]+\b|\)|(SELECT|FROM|WHERE|CREATE|INSERT|UPDATE|DELETE|DROP|ALTER|WITH|"
                          r"JOIN|LEFT|GROUP|ORDER|HAVING|VALUES|UNION|EXCEPT|LIMIT|BEGIN|COMMIT|PRAGMA)\b)|.*[;{}]\s*$",
                          re.IGNORECASE)
_SQL_WORD = re.compile(r"^\s*(SELECT|FROM|WHERE|CREATE|INSERT|UPDATE|DELETE|WITH)\b", re.IGNORECASE | re.MULTILINE)


def _script_language(text: str) -> str | None:
    """The language of a .txt that is really a script ("sql", or "" when it is code of no clear language), else None."""
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 5 or sum(bool(_SCRIPT_LINE.match(line)) for line in lines) < 0.5 * len(lines):
        return None
    return "sql" if len(_SQL_WORD.findall(text)) >= 2 else ""


def _fenced(text: str, rel: str, language: str) -> Parsed:
    """Code as one fenced block in its language, under its file name."""
    text = text.rstrip()
    fence = "```"
    while fence in text:  # a fence longer than any run of backticks inside
        fence += "`"
    name = Path(rel).name
    return Parsed([Document(doc_path(rel), f"# {name}\n\n{fence}{language}\n{text}\n{fence}\n",
                            title=name, source=rel)], title=name)


def _parse_text(text: str, rel: str, suffix: str) -> Parsed:
    if suffix == ".txt":
        # Code a server sent as text: hw1.java served as hw1.java.txt, or a lecture's SQL demo saved as .txt. Fenced,
        # it renders as code (unfenced, <Flight> and * vanish) and gets a summary like any code file.
        inner = posixpath.splitext(rel[:-4])[1].lower()
        language = CODE_LANGUAGES.get(inner)
        if language is None:
            language = _script_language(text)
        if language is not None:
            return _fenced(text, rel, language)
    title = None
    if suffix != ".txt":
        # The original keeps its own metadata block under raw/; ours replaces it in text/.
        try:
            meta, text = frontmatter.split(text)
            title = _clean(meta.get("title"))
        except ValueError:
            pass
    title = title or first_heading(text)
    return Parsed([Document(doc_path(rel), text, title=title, source=rel)], title=title)


_BARE_URL = re.compile(r"https?://[^\s<>\"']+")


def _link_bare_urls(soup) -> None:
    """Make each address written as plain text a link to itself.

    Markdown escapes underscores in plain text, which breaks an address that has one;
    a link to itself is written as <https://...> and needs no escaping.
    """
    from bs4 import Comment, NavigableString

    for text in list(soup.find_all(string=_BARE_URL)):
        if isinstance(text, Comment) or text.find_parent(["a", "code", "pre", "script", "style"]):
            continue
        pieces, start = [], 0
        for match in _BARE_URL.finditer(text):
            url = match.group(0).rstrip(".,;:!?")
            if url.endswith(")") and url.count("(") < url.count(")"):
                url = url[:-1]  # a closing bracket around the address, not part of it
            end = match.start() + len(url)
            pieces.append(NavigableString(text[start:match.start()]))
            link = soup.new_tag("a", href=url)
            link.string = url
            pieces.append(link)
            start = end
        pieces.append(NavigableString(text[start:]))
        for piece in pieces:
            text.insert_before(piece)
        text.extract()


_LATE_PART = re.compile(r"(.*)([BP]):([0-9a-f]+)", re.DOTALL)


def _place_streamed(soup) -> None:
    """Put the parts of a streamed page where they belong.

    A server that renders with React may send a page before all of it is ready: an empty <template id="B:1"> holds
    each late part's place, and the part follows at the page's end in a hidden <div id="S:1">, for a script to move
    (GitBook sends its code blocks so). No script runs here, so without this the part is lost with nothing to show for it.
    """
    from bs4 import Comment

    for place in soup.find_all("template", id=True):
        name = _LATE_PART.fullmatch(place["id"])
        part = soup.find(id=f"{name.group(1)}S:{name.group(3)}") if name else None
        if part is None or place.parent is None or part in place.parents:
            continue
        if name.group(2) == "B":  # what shows while the part is awaited, up to the comment that ends it, goes
            depth = 0
            for waiting in list(place.next_siblings):
                if isinstance(waiting, Comment):
                    if waiting in ("/$", "/&"):
                        if depth == 0:
                            break
                        depth -= 1
                    elif waiting in ("$", "$?", "$~", "$!", "&"):
                        depth += 1
                waiting.extract()
        for child in list(part.children):
            place.insert_before(child.extract())
        place.decompose()
        part.decompose()


_NEXT_DATA = "self.__next_f.push("


def _label_gitbook_code(soup, html: str) -> None:
    """Give each code block of a GitBook page its language, which the page has only in the data for its scripts."""
    if _NEXT_DATA not in html or '\\"syntax\\"' not in html:
        return
    decoder, data = json.JSONDecoder(), []
    for match in re.finditer(re.escape(_NEXT_DATA), html):
        try:
            sent, _ = decoder.raw_decode(html, match.end())
        except ValueError:
            continue
        if isinstance(sent, list) and len(sent) == 2 and isinstance(sent[1], str):
            data.append(sent[1])
    sent = "".join(data)  # one piece of data may be cut across several pushes

    def words(node: dict) -> str:
        if isinstance(node.get("text"), str):
            return re.sub(r"^\$\$", "$", node["text"])  # a text that starts with $ is sent with two
        return "".join(words(each) for each in [*(node.get("nodes") or []), *(node.get("leaves") or [])])

    languages = {}
    for match in re.finditer(r'\{"object":"block","type":"code",', sent):
        try:
            block, _ = decoder.raw_decode(sent, match.start())
            if syntax := block["data"].get("syntax"):
                languages["".join(words(block).split())] = str(syntax)
        except (ValueError, KeyError, AttributeError):
            continue  # not written as we know it: the code is kept, without its language
    for pre in soup.find_all("pre"):
        if language := languages.get("".join(pre.get_text().split())):
            pre["class"] = [*(pre.get("class") or []), f"language-{language}"]


_HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]
_DISPLAY_MATH = re.compile(r"\$\$.+?\$\$|\\\(.+?\\\)", re.DOTALL)


def _tidy_html(soup) -> None:
    """Fix what markdown would otherwise lose or break, before converting."""
    for tag, attr in (("img", "src"), ("a", "href")):
        for element in soup.find_all(tag, **{attr: True}):
            element[attr] = element[attr].strip().replace(" ", "%20")  # a link target cannot hold a space
    for code in soup.find_all("code"):
        # Code on several lines outside <pre> is a block, not an inline span that would join its lines.
        if code.find_parent("pre") is None and "\n" in code.get_text().strip():
            block = soup.new_tag("pre")
            code.wrap(block)
    for heading in soup.find_all(_HEADINGS):
        # Markdown headings hold only text: a picture inside one would be lost, so it goes just after.
        for picture in reversed(heading.find_all("img")):
            paragraph = soup.new_tag("p")
            paragraph.append(picture.extract())
            heading.insert_after(paragraph)
        if not heading.get_text(strip=True):
            heading.decompose()
    # A document's own bookmarks (Word's "#_heading=h.x") lead nowhere once it is markdown: point each
    # link at the heading its bookmark sits on, by that heading's anchor name, or keep only its text.
    anchors = {}
    for heading in soup.find_all(_HEADINGS):
        slug = re.sub(r"[^\w\- ]", "", heading.get_text(" ", strip=True).lower()).strip().replace(" ", "-")
        for marker in heading.find_all("a", id=True):
            anchors[marker["id"]] = slug
    for link in soup.find_all("a", href=True):
        if link["href"].startswith("#") and len(link["href"]) > 1:
            target = anchors.get(link["href"][1:])
            if target:
                link["href"] = f"#{target}"
            else:
                link.unwrap()
    for bold in soup.find_all(["strong", "b"]):
        # <b>Students(</b><b>id</b> would be written **Students(****id**: join neighbours into one run.
        following = bold.next_sibling
        while following is not None and getattr(following, "name", None) in ("strong", "b"):
            for child in list(following.children):
                bold.append(child)
            following.decompose()
            following = bold.next_sibling


def _close_list_items(soup) -> None:
    """Put each list item beside the one before it, where the page leaves out </li>.

    HTML lets a page leave it out: the next <li> ends the item. The parser does not know that and puts each item
    inside the one before, which would be written as one run-on line. Items in no list at all get one.
    """
    lists = ("ul", "ol", "menu", "dir")
    for item in soup.find_all("li"):  # in the page's order, so an item taken out of one is out before the next is
        inside = item.find_parent([*lists, "li"])
        if inside is not None and inside.name == "li":
            inside.insert_after(item.extract())
    for item in soup.find_all("li"):
        if item.parent is None or item.parent.name in lists:
            continue
        run, following = [item], item.next_sibling
        while following is not None and (getattr(following, "name", None) == "li"
                                         or isinstance(following, str) and not following.strip()):
            run.append(following)
            following = following.next_sibling
        around = soup.new_tag("ul")
        item.insert_before(around)
        for each in run:
            around.append(each.extract())


def _unescape_math(markdown: str) -> str:
    """Undo markdown escapes inside $$...$$ and \\(...\\): there they are TeX, and \\_ breaks a subscript."""
    return _DISPLAY_MATH.sub(lambda match: re.sub(r"\\([_*])", r"\1", match.group(0)), markdown)


def html_to_markdown(html: str) -> tuple[str, str | None]:
    from bs4 import BeautifulSoup
    from markdownify import MarkdownConverter

    class Converter(MarkdownConverter):
        # Markdown has no underline, yet it carries meaning (a key attribute): keep it as HTML.
        def convert_u(self, el, text, *args, **kwargs):
            return f"<u>{text}</u>" if text.strip() else text

        convert_ins = convert_u

    soup = BeautifulSoup(html, "html.parser")
    title = _clean(soup.title.get_text()) if soup.title else None
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    _close_list_items(soup)
    _link_bare_urls(soup)
    _tidy_html(soup)
    markdown = Converter(heading_style="ATX", sup_symbol="<sup>", sub_symbol="<sub>").convert(str(soup.body or soup))
    return _unescape_math(re.sub(r"\n{3,}", "\n\n", markdown)).strip(), title


# Page chrome that is never the content: navigation, banners, tables of contents, forms.
_CHROME = ("[role=navigation],[role=banner],[role=contentinfo],[role=search],#toc,.toc,#TOC,.navbar,.nav,.breadcrumb,"
           ".breadcrumbs,.sidebar,#sidebar,.skip-link,.site-header,.site-footer")
_MAIN = "main,article,[role=main],#content,#main,#main-content,.main-content,.content,.main"
_LETTERS = {"a": "abcdefghijklmnopqrstuvwxyz", "A": "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}


def web_page_markdown(html: str, url: str | None = None) -> tuple[str, str | None]:
    """A web page's main content as markdown, keeping its headings, links, lists, code and tables.

    Navigation, banners and the like are dropped; links and pictures are made absolute against `url`.
    """
    from bs4 import BeautifulSoup
    from markdownify import markdownify

    soup = BeautifulSoup(html, "html.parser")
    title = _clean(soup.title.get_text()) if soup.title else None
    _place_streamed(soup)
    _label_gitbook_code(soup, html)
    _close_list_items(soup)
    for tag in soup(["script", "style", "noscript", "template", "nav", "header", "footer", "aside", "form", "button"]):
        tag.decompose()
    for tag in soup.select(_CHROME):
        tag.decompose()
    main = soup.select_one(_MAIN) or soup.body or soup
    if url:
        for tag, attr in (("a", "href"), ("img", "src")):
            for element in main.find_all(tag, **{attr: True}):
                target = element[attr].strip()
                if not target.startswith(("#", "mailto:", "javascript:", "data:")):
                    element[attr] = urljoin(url, target)
    for code in main.find_all("code"):
        if code.find_parent("pre") is None:
            code.string = " ".join(code.get_text().split())  # inline code stays on its line
    for math in main.select(".arithmatex, .math, script[type^='math/tex']"):
        tex = math.get_text().strip()  # MathJax source: \(x\) inline, \[x\] for a display
        display = tex.startswith("\\[") or math.name == "div" or "display" in (math.get("type") or "")
        tex = re.sub(r"^\\[(\[]|\\[)\]]$", "", tex).strip()
        math.replace_with(f"$${tex}$$" if display else f"${tex}$")
    for ol in main.find_all("ol", type=True):
        letters = _LETTERS.get(ol["type"])
        if letters:  # a list lettered a, b, c on the page keeps its letters: questions are named by them
            for index, item in enumerate(ol.find_all("li", recursive=False)):
                item.insert(0, f"{letters[index % 26]}. ")
            ol.name = "ul"

    def language(element) -> str:
        # The language is on <pre> or, as most sites write it, on the <code> inside it.
        inner = element.find("code") if hasattr(element, "find") else None
        names = " ".join([*(element.get("class") or []), *((inner.get("class") or []) if inner is not None else [])])
        found = re.search(r"(?:language|lang|highlight)-([\w+#-]+)", names)
        return found.group(1) if found else ""

    # Underscores are left as they are: inside math and identifiers they are not emphasis.
    markdown = markdownify(str(main), heading_style="ATX", bullets="-", code_language_callback=language,
                           escape_underscores=False)
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)
    return re.sub(r"\n{3,}", "\n\n", markdown).strip(), title


def _parse_html(html: str, rel: str) -> Parsed:
    markdown, title = web_page_markdown(html)
    title = title or first_heading(markdown)
    return Parsed([Document(doc_path(rel), markdown, title=title, source=rel)], title=title)


_MONOSPACED = re.compile(r"courier|mono|consol|menlo|inconsolata|typewriter|source ?code|fira ?code", re.IGNORECASE)


def _parse_pdf(path: Path, rel: str, media_base: str | None = None) -> Parsed:
    from pypdf import PdfReader

    # pypdf raises many different error types on damaged files; report them all the same way.
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise RefsError(f"{path.name}: the PDF is password-protected; save an unprotected copy and add that")
        read: list[page_text.Page] = []
        landscape = 0
        pictures = _Pictures(media_link(rel, media_base))
        shown: dict[int, list[str]] = {}  # each page's pictures, as lines of its text
        unread: set[int] = set()  # pages with math or symbols whose characters the PDF does not give
        for number, page in enumerate(reader.pages, 1):
            runs: list[tuple[object, str]] = []
            sizes: list[tuple[float, str]] = []
            mono: list[str] = []
            bottom: list[str] = []
            box = page.mediabox
            band = float(box.bottom) + 0.07 * float(box.height)

            def visit(text, cm, tm, font, size, runs=runs, sizes=sizes, mono=mono, bottom=bottom, band=band,
                      number=number):
                if font is not None and _unreadable_symbols(font.get("/BaseFont"), text):
                    unread.add(number)
                # Which font drew each private-use code: Symbol and Wingdings give one code different meanings.
                if font is not None and glyphs.PRIVATE_USE.search(text):
                    runs.append((font.get("/BaseFont"), text))
                if text.strip() and size:  # the type's size on the page, for finding a slide's title
                    sizes.append((size * math.hypot(tm[2], tm[3]) * math.hypot(cm[2], cm[3]), text))
                if font is not None and text.strip() and _MONOSPACED.search(str(font.get("/BaseFont") or "")):
                    mono.append(text)  # set as code
                if text.strip() and tm[4] * cm[1] + tm[5] * cm[3] + cm[5] < band:
                    bottom.append(text)  # where footers sit

            text = glyphs.tidy((page.extract_text(visitor_text=visit) or "").strip(), runs)
            sizes = [(size, glyphs.tidy(run, runs)) for size, run in sizes]
            turned = int(page.get("/Rotate") or 0) % 180 == 90
            landscape += (float(box.width) > float(box.height)) != turned
            try:
                for count, image in enumerate(page.images, 1):
                    ext = posixpath.splitext(image.name)[1].lstrip(".").lower() or "png"
                    shown.setdefault(number, []).append((f"{rel}/page-{number:02d}-{count}.{ext}", _stored_jpeg(image)
                                                         or image.data))
            except Exception:  # an image stored in a way pypdf cannot decode: the page's text still counts
                pass
            read.append(page_text.Page(number, text, sizes, [glyphs.tidy(run, runs) for run in mono],
                                       [glyphs.tidy(run, runs) for run in bottom]))
        # Slides are landscape; their builds, titles and bullets are tidied, as well as any document's running footer.
        pages, tidied = page_text.tidy(read, slides=landscape > len(read) / 2) if read else ([], {})
        pages = _with_pictures(pages, shown, pictures)
        pages = [_escape_angles(_note_unread(page, unread)) for page in pages]
        info = reader.metadata
        title = _clean(info.title) if info else None
        author = _clean(info.author) if info else None
    except RefsError:
        raise
    except Exception as exc:
        raise RefsError(f"{path.name}: cannot read this PDF ({exc})") from exc
    if not pages:
        raise RefsError(f"{path.name}: no extractable text; it is probably a scanned PDF. "
                        f"Run OCR on it and add the result, or add its text as a markdown file")
    documents = [Document(doc_path(rel), "\n\n".join(pages), title=title or path.stem, source=rel, meta=tidied or None)]
    return Parsed(documents, title=title, author=author, media=pictures.media)


_MATH_FONT = re.compile(r"math|symbol", re.IGNORECASE)
_PUNCTUATION_ONLY = re.compile(r"[!-/:-@\[-`{-~]+")
UNREAD_NOTE = "*(Some symbols on this page could not be read from the PDF; see the page itself.)*"


def _unreadable_symbols(font_name: object, text: str) -> bool:
    """Whether a run in a math or symbol font came out as characters it cannot mean.

    Office equations are drawn in a math font whose character map often sends its letters to
    punctuation, and a Symbol font with no map gives Latin letters for Greek ones: either way the
    text says something other than the page.
    """
    name, run = str(font_name or ""), text.strip()
    if not run or not _MATH_FONT.search(name):
        return False
    if "symbol" in name.lower():
        return bool(re.search(r"[A-Za-z]", run))
    return bool(_PUNCTUATION_ONLY.fullmatch(run))


def _note_unread(page: str, unread: set[int]) -> str:
    heading = re.match(r"## Page (\d+)", page)
    return f"{page.rstrip()}\n\n{UNREAD_NOTE}" if heading and int(heading.group(1)) in unread else page


def _escape_angles(text: str) -> str:
    """Keep "<name>" in a syntax visible: outside code, markdown would read it as an HTML tag."""
    out = []
    for line, code in fenced_lines(text.split("\n")):
        if not code:
            parts = line.split("`")
            line = "`".join(re.sub(r"<(?=[A-Za-z/])(?!https?:)", r"\\<", part) if index % 2 == 0 else part
                            for index, part in enumerate(parts))
        out.append(line)
    return "\n".join(out)


def _stored_jpeg(image) -> bytes | None:
    """A PDF's JPEG as the PDF stores it, where it needs nothing done to show as it does on the page.

    pypdf decodes a JPEG and encodes it again, losing more each time; the stored one is the original.
    One with a soft mask, an inverted range or colours a browser may show wrongly is left to pypdf.
    """
    try:
        stream = image.indirect_reference.get_object() if image.indirect_reference is not None else None
        if stream is None:
            return None
        filters = stream.get("/Filter")
        filters = list(filters) if isinstance(filters, list) else [filters]
        space = stream.get("/ColorSpace")
        space = space.get_object() if hasattr(space, "get_object") else space
        plain = space in ("/DeviceRGB", "/DeviceGray") or (
            isinstance(space, list) and space and space[0] == "/ICCBased"
            and space[1].get_object().get("/N") in (1, 3))
        if filters != ["/DCTDecode"] or not plain or "/SMask" in stream or "/Mask" in stream or "/Decode" in stream:
            return None
        data = stream.get_data()
        return data if images.kind(data) == "jpg" else None
    except Exception:  # anything unexpected: pypdf's own reading of it
        return None


def _with_pictures(pages: list[str], shown: dict[int, list[tuple[str, bytes]]], pictures: _Pictures) -> list[str]:
    """Each page's text with its pictures under it. An earlier build's pictures go on the page that completes it."""
    waiting: dict[int, list[tuple[str, bytes]]] = {}
    numbered = []
    for block in pages:
        heading = re.match(r"## Page (\d+)", block)
        numbered.append((int(heading.group(1)) if heading else None, block))
    for number, block in numbered:
        build = re.search(r"completed on page (\d+)", block) if number is not None else None
        if build and int(build.group(1)) > number:
            waiting.setdefault(int(build.group(1)), []).extend(shown.get(number, []))
    out = []
    for number, block in numbered:
        build = re.search(r"completed on page (\d+)", block) if number is not None else None
        lines = []
        if number is not None and not (build and int(build.group(1)) > number):
            for name, data in [*waiting.get(number, []), *shown.get(number, [])]:
                if (line := pictures.line(name, data)) is not None:
                    lines.append(line)
        else:
            for name, data in shown.get(number, []) if number is not None else []:
                pictures.add(name, data)  # saved, and shown on the page that completes the build
        out.append(block.rstrip() + "".join(f"\n\n{line}" for line in lines))
    return out


def _parse_epub(path: Path, rel: str) -> Parsed:
    try:
        with zipfile.ZipFile(path) as archive:
            container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
            opf_path = container.find(".//c:rootfile", _EPUB_NS).get("full-path")
            opf = ElementTree.fromstring(archive.read(opf_path))
            hrefs = {item.get("id"): item.get("href") for item in opf.findall(".//opf:manifest/opf:item", _EPUB_NS)}
            documents = []
            for itemref in opf.findall(".//opf:spine/opf:itemref", _EPUB_NS):
                href = hrefs.get(itemref.get("idref"))
                if not href:
                    continue
                name = posixpath.normpath(posixpath.join(posixpath.dirname(opf_path), unquote(href)))
                if name.startswith(("/", "..")) or name not in archive.namelist():
                    continue
                markdown, _ = html_to_markdown(archive.read(name).decode("utf-8", errors="replace"))
                if markdown:
                    chapter = first_heading(markdown) or posixpath.splitext(posixpath.basename(name))[0]
                    documents.append(Document(doc_path(f"{rel}/{name}"), markdown, title=chapter, source=rel))
            title = _clean(opf.findtext(".//dc:title", namespaces=_EPUB_NS))
            author = _clean(opf.findtext(".//dc:creator", namespaces=_EPUB_NS))
    except (zipfile.BadZipFile, KeyError, AttributeError, ElementTree.ParseError) as exc:
        raise RefsError(f"{path.name}: not a readable EPUB ({exc})") from exc
    if not documents:
        raise RefsError(f"{path.name}: no readable chapters found")
    return Parsed(documents, title=title, author=author)


def _table(table) -> str:
    rows = [[" ".join(cell.text.split()).replace("|", "\\|") for cell in row.cells] for row in table.rows]
    if not rows:
        return ""
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * len(rows[0])]
    lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


_DOCX_NS = {
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
}


def _parse_docx(path: Path, rel: str, media_base: str | None = None) -> Parsed:
    """A Word document: headings, lists and tables become markdown, and its pictures are saved."""
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        import mammoth

    base = media_link(rel, media_base)
    found: list[tuple[str, bytes]] = []

    def keep(image) -> dict:
        with image.open() as stream:
            data = stream.read()
        ext = (image.content_type or "image/png").split("/")[-1].replace("jpeg", "jpg").split("+")[0]
        found.append(images.viewable(f"{rel}/image-{len(found) + 1}.{ext}", data))
        return {"src": base + found[-1][0]}

    # mammoth raises many different error types on damaged files; report them all the same way.
    try:
        with path.open("rb") as file:
            html = mammoth.convert_to_html(file, convert_image=mammoth.images.img_element(keep)).value
        title = author = None
        with zipfile.ZipFile(path) as archive:
            if "docProps/core.xml" in archive.namelist():
                core = ElementTree.fromstring(archive.read("docProps/core.xml"))
                title = _clean(core.findtext("dc:title", namespaces=_DOCX_NS))
                author = _clean(core.findtext("dc:creator", namespaces=_DOCX_NS))
    except Exception as exc:
        raise RefsError(f"{path.name}: cannot read this Word document ({exc})") from exc

    markdown, _ = html_to_markdown(html)
    if not markdown:
        raise RefsError(f"{path.name}: the document has no text")
    name = title or first_heading(markdown) or path.stem
    # Its pictures are where the document has them, so they are figures already.
    return Parsed([Document(doc_path(rel), markdown, title=name, source=rel)], title=title, author=author, media=found)


def _chart(chart) -> str:
    """A chart as the table of numbers behind it, which says more than a picture of it would."""
    try:
        plot = chart.plots[0]
        categories = [str(category) for category in plot.categories]
        series = [(entry.name or f"Series {position}", list(entry.values)) for position, entry in enumerate(plot.series, 1)]
        if not series:
            raise ValueError("no data")
        lines = ["| | " + " | ".join(name.replace("|", "\\|") for name, _ in series) + " |",
                 "| --- |" + " --- |" * len(series)]
        for row in range(max(len(categories), *(len(values) for _, values in series))):
            label = categories[row] if row < len(categories) else ""
            cells = ["" if row >= len(values) or values[row] is None else f"{values[row]:g}" for _, values in series]
            lines.append(f"| {label.replace('|', chr(92) + '|')} | " + " | ".join(cells) + " |")
        heading = chart.chart_title.text_frame.text.strip() if chart.has_title and chart.chart_title.has_text_frame else ""
        return f"**Chart{': ' + heading if heading else ''}**\n\n" + "\n".join(lines)
    except Exception:  # a chart type whose data python-pptx does not expose
        return "*(A chart whose data could not be read.)*"


def _parse_pptx(path: Path, rel: str, media_base: str | None = None) -> Parsed:
    """A slide deck becomes its slides' own text, with charts as tables and its pictures in place."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    def shapes_in(container):
        for shape in container:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                yield from shapes_in(shape.shapes)
            else:
                yield shape

    slides: list[str] = []
    hidden: list[int] = []
    pictures = _Pictures(media_link(rel, media_base))
    # python-pptx raises many different error types on damaged files; report them all the same way.
    try:
        deck = Presentation(str(path))
        for number, slide in enumerate(deck.slides, 1):
            title_shape = slide.shapes.title
            title = _clean(title_shape.text_frame.text) if title_shape is not None and title_shape.has_text_frame else None
            where = f"Slide {number}: {title}" if title else f"Slide {number}"

            blocks: list[str] = []
            if slide.element.get("show") in ("0", "false"):
                # Still numbered as PowerPoint numbers it, but a PDF of the deck usually leaves it out.
                hidden.append(number)
                blocks.append("*(Hidden slide: not shown when the deck is presented.)*")
            bullets: list[str] = []
            images: list[tuple[str, bytes]] = []
            for shape in shapes_in(slide.shapes):
                if title_shape is not None and shape.shape_id == title_shape.shape_id:
                    continue
                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    try:
                        images.append((f"{rel}/slide-{number:02d}-{len(images) + 1}.{shape.image.ext}", shape.image.blob))
                    except Exception:  # linked rather than embedded, so there is nothing to save
                        pass
                elif getattr(shape, "has_chart", False) or getattr(shape, "has_table", False):
                    if bullets:
                        blocks.append("\n".join(bullets))
                        bullets = []
                    blocks.append(_chart(shape.chart) if getattr(shape, "has_chart", False) else _table(shape.table))
                elif shape.has_text_frame:
                    for paragraph in shape.text_frame.paragraphs:
                        if text := " ".join(paragraph.text.split()):
                            bullets.append(f"{'  ' * paragraph.level}- {text}")
            if bullets:
                blocks.append("\n".join(bullets))
            notes_frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
            blocks += [line for name, data in images if (line := pictures.line(name, data)) is not None]
            if notes_frame is not None and notes_frame.text.strip():
                blocks.append(f"### Speaker notes\n\n{notes_frame.text.strip()}")
            slides.append("\n\n".join([f"## {where}", *blocks]))
        title = _clean(deck.core_properties.title)
        author = _clean(deck.core_properties.author)
    except Exception as exc:
        raise RefsError(f"{path.name}: cannot read this slide deck ({exc})") from exc

    if not slides:
        raise RefsError(f"{path.name}: the deck has no slides")
    name = title or path.stem
    # Recorded so that a slide can be matched to its page in a PDF of the deck, which may omit hidden slides.
    counts = {"slides": len(slides), **({"hidden_slides": hidden} if hidden else {})}
    documents = [Document(doc_path(rel), "\n\n".join(slides), title=name, source=rel, meta=counts)]
    return Parsed(documents, title=title, author=author, media=pictures.media)


@dataclass
class Fetched:
    """What a URL returned: a web page, or a file of one of the supported types."""

    url: str
    data: bytes
    suffix: str  # ".html" for a web page, otherwise the kind of file, such as ".pdf"
    charset: str = "utf-8"

    def text(self) -> str:
        try:
            return self.data.decode(self.charset, errors="replace")
        except LookupError:
            return self.data.decode("utf-8", errors="replace")

    def file_name(self) -> str:
        """A safe name to store a downloaded file under, taken from the end of the URL."""
        name = re.sub(r"[^\w. -]", "_", posixpath.basename(unquote(urlsplit(self.url).path))).strip(" .")
        if not name:
            name = "download"
        if self.suffix in ARCHIVE_SUFFIXES and posixpath.splitext(name)[1].lower() in ARCHIVE_SUFFIXES:
            return name  # what an archive holds is told by its bytes: x.tgz sent as application/gzip stays x.tgz
        return name if name.lower().endswith(self.suffix) else f"{name}{self.suffix}"


# Formats no converter here reads, named by their extension (servers often send them under a wrong type, such as a
# Keynote deck as application/pgp-keys), with what to add instead.
_UNCONVERTIBLE = {
    ".key": "a Keynote deck: export it as PDF or PPTX and add that (courses often link a PDF of the same deck beside it)",
    ".pages": "a Pages document: export it as PDF or DOCX and add that",
    ".numbers": "a Numbers spreadsheet: export it as CSV and add that",
    ".ppt": "an old PowerPoint file: save it as .pptx and add that",
    ".doc": "an old Word file: save it as .docx and add that",
}


def unconvertible(name: str) -> str | None:
    """What to do instead, for a file whose extension names a format nothing here reads."""
    return _UNCONVERTIBLE.get(posixpath.splitext(name)[1].lower())


_GZIP_MAGIC = b"\x1f\x8b"
# Asked for so that a server compresses only in ways `_decoded` can undo; some (the Wayback Machine) compress anyway.
_HEADERS = {"User-Agent": "course-copilot", "Accept-Encoding": "gzip, deflate"}


def archive_kind(head: bytes) -> str | None:
    """'zip', 'gzip' or 'tar' for an archive, told by its first 512 bytes rather than by a name that may lie."""
    if head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06"):
        return "zip"
    if head.startswith(_GZIP_MAGIC):
        return "gzip"
    if head[257:262] == b"ustar":
        return "tar"
    return None


def gunzip(data: bytes, limit: int, name: str) -> bytes:
    """A gzip file's contents, refused when they would unpack to more than `limit` bytes."""
    try:
        out = zlib.decompressobj(zlib.MAX_WBITS | 16).decompress(data, limit + 1)
    except zlib.error as exc:
        raise RefsError(f"{name} is not a readable gzip file ({exc})") from exc
    if len(out) > limit:
        raise RefsError(f"{name} unpacks to more than {limit // (1024 * 1024)} MB: a dataset, not a course's code or "
                        f"handouts; record it as material the library does not hold")
    return out


def gzip_name(data: bytes) -> str | None:
    """The file name a gzip file records for what it holds, if it records one."""
    if len(data) < 10 or not data.startswith(_GZIP_MAGIC) or not data[3] & 0x08:
        return None
    at = 10
    if data[3] & 0x04:  # an extra field comes first
        at += 2 + int.from_bytes(data[10:12], "little")
    end = data.find(b"\0", at)
    name = data[at:end].decode("latin-1") if end > at else ""
    return posixpath.basename(name.replace("\\", "/")) or None


def _decoded(data: bytes, encoding: str | None, limit: int, url: str, sniff: bool = True) -> bytes:
    """A response body with its Content-Encoding undone, no more than `limit` + 1 bytes of it.

    A body that starts as gzip does is unpacked even when the server did not say so: none of the
    formats read here starts that way, so it can only be a compressed copy of one.
    """
    codings = [c.strip().lower() for c in (encoding or "").split(",") if c.strip().lower() not in ("", "identity")]
    if not codings and sniff and data.startswith(_GZIP_MAGIC):
        codings = ["gzip"]
    for coding in reversed(codings):  # codings are listed in the order they were applied
        if coding in ("gzip", "x-gzip"):
            if not data.startswith(_GZIP_MAGIC):
                continue  # labelled but not compressed: some servers say gzip about a plain body
            attempts = [zlib.MAX_WBITS | 16]
        elif coding == "deflate":
            attempts = [zlib.MAX_WBITS, -zlib.MAX_WBITS]  # zlib-wrapped as the standard says, or raw as some send it
        else:
            raise RefsError(f"cannot fetch {url}: it came compressed as {coding!r}, which cannot be unpacked here")
        for wbits in attempts:
            try:
                unpacker = zlib.decompressobj(wbits)
                data = unpacker.decompress(data, limit + 1)
                break
            except zlib.error as exc:
                error = exc
        else:
            raise RefsError(f"cannot fetch {url}: its {coding} compression is damaged ({error})")
    return data


def fetch(url: str) -> Fetched:
    """Download a web page or a supported file. Only called for http and https URLs."""
    request = urllib.request.Request(url, headers=_HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            content_type = response.headers.get_content_type()
            if content_type.startswith(("video/", "audio/")):
                raise RefsError(MEDIA_HELP.format(url=url))
            suffix = _CONTENT_TYPES.get(content_type)
            # Many servers send files as plain text or as unnamed bytes; then the URL says what it is.
            named = posixpath.splitext(urlsplit(response.geturl()).path)[1].lower()
            if content_type in _VAGUE_TYPES and named in (SUPPORTED_SUFFIXES | ARCHIVE_SUFFIXES) - HTML_SUFFIXES:
                suffix = named
            if named == ".ipynb" and suffix == ".json":
                suffix = named  # a notebook is JSON, and often served as such
            if (instead := unconvertible(urlsplit(response.geturl()).path)) and suffix in (None, ".txt"):
                raise RefsError(f"{url} is {instead}")
            if suffix is None:
                raise RefsError(
                    f"{url} is {content_type}, which cannot be converted to text "
                    f"(supported: web pages and {', '.join(sorted(SUPPORTED_SUFFIXES))} files)"
                )
            archive = suffix in ARCHIVE_SUFFIXES
            limit = MAX_PAGE_BYTES if suffix == ".html" else MAX_ARCHIVE_BYTES if archive else MAX_FILE_BYTES
            # A .gz file is the gzip itself, kept packed for the archive reader; only a page sent packed is unpacked.
            data = _decoded(response.read(limit + 1), response.headers.get("Content-Encoding"), limit, url,
                            sniff=not archive)
            charset = response.headers.get_content_charset() or "utf-8"
    except (OSError, ValueError) as exc:  # URLError and timeouts are both OSError
        raise RefsError(f"cannot fetch {url}: {exc}") from exc
    if len(data) > limit:
        raise RefsError(f"{url} is larger than {limit // (1024 * 1024)} MB; download it and add it by path instead")
    return Fetched(url, data, suffix, charset)


def parse_web_page(html: str, url: str) -> Parsed:
    """Keep the main content of a fetched page and drop navigation and other chrome."""
    import warnings

    with warnings.catch_warnings():
        # Its HTTP client warns about optional proxy support we never use; keep stderr clean.
        warnings.simplefilter("ignore")
        import trafilatura

    # The page's own structure first: headings, links, lists and code are what a reader navigates by.
    markdown, page_title = web_page_markdown(html, url)
    info = trafilatura.extract_metadata(html, default_url=url)
    title = (_clean(info.title) if info else None) or page_title
    author = _clean(info.author) if info else None
    if len(markdown) < 200:  # the page's layout hid its content from us; let trafilatura look for it
        extracted = trafilatura.extract(html, url=url, output_format="markdown", include_tables=True,
                                        include_links=True, include_images=True, favor_recall=True)
        if extracted and len(extracted) > len(markdown):
            markdown = extracted
    title = _page_title(title or first_heading(markdown or ""))
    document = Document("page.md", glyphs.plain_math(markdown or ""), title=title, source="page.html", url=url)
    return Parsed([document], title=title, author=author)


def fetch_image(url: str) -> tuple[bytes, str] | None:
    """Download one picture from a web page. Returns its bytes and file extension, or None if it is not one."""
    request = urllib.request.Request(url, headers=_HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            ext = _IMAGE_TYPES.get(response.headers.get_content_type())
            data = _decoded(response.read(MAX_IMAGE_BYTES + 1), response.headers.get("Content-Encoding"),
                            MAX_IMAGE_BYTES, url)
    except (OSError, ValueError, RefsError):
        return None
    return (data, ext) if ext and len(data) <= MAX_IMAGE_BYTES else None


def keep_page_images(parsed: Parsed, url: str, name: str, fetch=fetch_image) -> None:
    """Download the pictures a web page shows and point the page's text at the saved copies.

    A picture that cannot be fetched keeps its original address. `name` is what the page's
    files are called, so pictures from several pages of one reference do not collide.
    """
    document = parsed.documents[0]
    base = media_link(document.path, None)
    saved: dict[str, tuple[str, bytes]] = {}
    local: dict[str, str] = {}
    for match in _IMAGE.finditer(document.markdown):
        target = match.group(2) or match.group(3)
        if target in local or len(saved) >= MAX_PAGE_IMAGES or target.startswith("data:"):
            continue
        fetched = fetch(urljoin(url, target))
        if fetched is None:
            continue
        data, ext = fetched
        image = images.viewable(f"{name}/image-{len(saved) + 1}.{ext}", data)
        if not images.is_viewable(*image):
            continue  # a drawing (SVG) or a type nothing here can read: the page keeps its address
        local[target] = base + image[0]
        saved[local[target]] = image

    def point(match: re.Match) -> str:
        target = match.group(2) or match.group(3)
        return f"![{match.group(1)}]({link_target(local[target])})" if target in local else match.group(0)

    document.markdown = _IMAGE.sub(point, document.markdown)
    parsed.media = list(saved.values())
