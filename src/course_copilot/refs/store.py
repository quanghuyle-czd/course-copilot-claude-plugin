"""The library on disk: a folder of markdown per reference, plus a search index over them."""

from __future__ import annotations  # the class has a method called `list`, which would shadow the type in signatures

import hashlib
import json
import os
import posixpath
import re
import shutil
import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote

from course_copilot import assessment, frontmatter
from course_copilot.markdown import link, link_target, without_fenced
from course_copilot.refs import BASES, CONTENT_LABELS, ID_PATTERN, KIND_FOLDERS, KINDS, RefsError
from course_copilot.refs.outline import (ASSESSMENT, WEEK, Unit, as_data, as_date, attach, check_outline, keep,
                                         read_outline, render_outline, tagged, teaching, topic_key, walk, week_of,
                                         with_weeks)
from course_copilot.refs.page_images import is_page_image, page_image
from course_copilot.refs.shared import SharedLibrary, discover
from course_copilot.refs.split import Section, split_markdown

DB_NAME = "refs.db"
INDEX_FILE = "index.md"
TEXT_DIR = "text"
RAW_DIR = "raw"
MEDIA_DIR = "media"
# What a reference is and how its parts fit together, written by whoever collected it: beside index.md, read first.
CONTEXT_FILE = "context.md"
# How a course is taught, written by whoever collected it: the second file beside index.md, read after the context.
STYLE_FILE = "style.md"
STYLE_ROLE = "style"
# The files at a reference's top that are ours and searchable, as `course refs show` and links name them.
TOP_FILES = (CONTEXT_FILE, STYLE_FILE)
SCHEMA_VERSION = 14

# The library a reference is in when it is the person's own rather than from a shared library.
OWN = "own"

# Comments are guidance for whoever fills a file in, and pictures are not text: neither is searched.
# On a page of a PDF no one has transcribed: its text is as the converter found it, which can be garbled. It says so
# to the reader, not how the text was taken. Kept out of search; it goes when the page is transcribed.
UNCHECKED_NOTE = "_Not yet checked against the page: words may be missing or out of order._"
_NOT_TEXT = re.compile(r"<!-- slides -->.*?<!-- /slides -->|<!--.*?-->|!\[[^\]]*\]\([^)]*\)|" + re.escape(UNCHECKED_NOTE),
                       re.DOTALL)

# Everything here is derived from the markdown files and can be rebuilt from them.
SCHEMA = f"""
CREATE TABLE refs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    author TEXT,
    url TEXT,
    added TEXT NOT NULL,
    link_only INTEGER NOT NULL DEFAULT 0,
    library TEXT NOT NULL,
    dir TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '{{}}',
    part_of TEXT
);
CREATE TABLE ref_details (
    ref_id TEXT NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    value TEXT NOT NULL
);
CREATE INDEX ref_details_by_value ON ref_details(key, value);
CREATE TABLE ref_links (
    ref_id TEXT NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    file TEXT NOT NULL,
    heading TEXT NOT NULL,
    target TEXT NOT NULL,
    fragment TEXT NOT NULL DEFAULT '',
    line TEXT NOT NULL,
    lead TEXT
);
CREATE INDEX ref_links_by_target ON ref_links(target);
CREATE TABLE files (
    ref_id TEXT NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    file TEXT NOT NULL,
    title TEXT NOT NULL,
    role TEXT
);
CREATE TABLE libraries (
    name TEXT PRIMARY KEY,
    stamp TEXT NOT NULL
);
CREATE TABLE sections (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    ref_id TEXT NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    file TEXT NOT NULL,
    content TEXT NOT NULL,
    based_on TEXT,
    url TEXT,
    role TEXT,
    weight REAL NOT NULL DEFAULT 1
);
CREATE INDEX sections_by_ref ON sections(ref_id, position);
CREATE VIRTUAL TABLE sections_fts USING fts5(heading, body, document, tokenize = 'porter unicode61');
CREATE TABLE figures (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    ref_id TEXT NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    file TEXT NOT NULL,
    label TEXT NOT NULL,
    image TEXT NOT NULL,
    described INTEGER NOT NULL DEFAULT 0,
    url TEXT
);
CREATE VIRTUAL TABLE figures_fts USING fts5(place, context, description, tokenize = 'porter unicode61');
PRAGMA user_version = {SCHEMA_VERSION};
"""


@dataclass
class Document:
    """One source file converted to markdown."""

    path: str  # where it goes under text/, always ending in .md
    markdown: str
    title: str | None = None
    source: str | None = None  # the original, a path under raw/ (written as `original`), or a URL when none is stored
    content: str = "extracted"  # "extracted" (the source's own words) or "described" (an account of it)
    based_on: str | None = None  # for described text: what it was written from
    url: str | None = None  # where this file is online, when a reference spans several pages
    meta: dict | None = None  # anything else worth recording in the file's metadata block


def locator(file: str, heading: str) -> str:
    """Human-readable position inside a reference, for citing."""
    return " › ".join(part for part in (file, heading) if part)


def _label(row: sqlite3.Row) -> dict:
    """Whether a section is the source's own words or an account of it, and if so based on what."""
    label = {"content": row["content"]}
    if row["content"] in ("described", "transcribed"):
        label["based_on"] = row["based_on"]
    if row["url"]:
        label["url"] = row["url"]  # the page this section came from, more exact than the reference's origin
    return label


def _section_key(ref_id: str, file: str, heading: str, occurrence: int, attempt: int = 0) -> str:
    """A section's public id. It depends only on where the section is, so it survives a reindex.

    The same reference, file and heading give the same key however the text under the heading
    changes; `occurrence` tells apart sections that share a heading, such as the parts of a long one.
    """
    place = "\n".join((ref_id, file, heading, str(occurrence), str(attempt)))
    return hashlib.sha1(place.encode("utf-8")).hexdigest()[:10]


# A picture as a line of a text file: ![alt](target), the target bare or in <>.
_PICTURE = re.compile(r"!\[([^\]]*)\]\(\s*(?:<([^>]+)>|([^)\s]+))[^)]*\)")
# Smaller pictures are icons, bullets and tracking pixels, not figures anyone would look for.
MIN_FIGURE_BYTES = 2000
FIGURE_CONTEXT_CHARS = 600
# Alt text that someone wrote after looking at the picture starts so, to keep it apart from the source's own.
DESCRIBED = "Described:"
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t#]*$", re.MULTILINE)


def described(alt: str) -> str | None:
    """Our description in a picture's alt text, or None if no one has described it."""
    alt = alt.strip()
    return alt[len(DESCRIBED):].strip() if alt.startswith(DESCRIBED) else None


def is_decorative(description: str | None) -> bool:
    """A picture someone looked at and found carries nothing: a banner, a logo. It is no figure."""
    return (description or "").strip().rstrip(".").lower() == "decorative"


def _plain(markdown: str) -> str:
    text = _PICTURE.sub(" ", markdown)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return " ".join(re.sub(r"[#*_`|>]+", " ", text).split())


def inline_figures(body: str) -> list[dict]:
    """The pictures a text file shows, each with the heading it is under, the text around it, and any description."""
    headings = [(match.start(), match.end(), match.group(2), len(match.group(1))) for match in _HEADING.finditer(body)]
    found = []
    for match in _PICTURE.finditer(body):
        above = [h for h in headings if h[0] < match.start()]
        # Its section runs to the next heading as high as its own: a slide's speaker notes are part of the slide.
        level = above[-1][3] if above else 0
        after = [h for h in headings if h[0] > match.start() and h[3] <= level]
        start = above[-1][1] if above else 0
        end = after[0][0] if after else len(body)
        alt = match.group(1)
        description = described(alt)
        around = body[max(start, match.start() - FIGURE_CONTEXT_CHARS):min(end, match.end() + FIGURE_CONTEXT_CHARS)]
        context = _plain(around)
        if description is None and alt.strip():
            context = f"{alt.strip()} {context}"  # the source's own words for it
        if len(context) > FIGURE_CONTEXT_CHARS:
            context = context[:FIGURE_CONTEXT_CHARS].rsplit(" ", 1)[0] + " …"
        found.append({"target": match.group(2) or match.group(3), "alt": alt,
                      "where": above[-1][2] if above else "Start of the document",
                      "context": context, "description": description or ""})
    return found


def _renamed_pictures(folder: Path, path: Path, old: str, new: str) -> str:
    """`old`, its pictures named as `new` names the same ones: matched by their bytes, where the name is gone."""
    digests: dict[str, str] = {}

    def digest(match: re.Match) -> str | None:
        shown = _shown(folder, path, match)
        if shown and shown not in digests and (folder / shown).is_file():
            digests[shown] = hashlib.sha1((folder / shown).read_bytes()).hexdigest()
        return digests.get(shown or "")

    names = {key: match.group(2) or match.group(3) for match in _PICTURE.finditer(new) if (key := digest(match))}
    here = _targets(new)

    def rename(match: re.Match) -> str:
        target = match.group(2) or match.group(3)
        if target in here or (name := names.get(digest(match) or "")) is None:
            return match.group(0)
        return match.group(0).replace(target, name, 1) if target not in match.group(1) else f"![{match.group(1)}]({name})"

    return _PICTURE.sub(rename, old)


def carry_descriptions(new: str, old: str) -> str:
    """`new`, with each picture described as `old` describes it: descriptions survive the file being written again."""
    kept = {}
    for match in _PICTURE.finditer(old):
        if described(match.group(1)) is not None:
            kept[match.group(2) or match.group(3)] = match.group(1)

    def put(match: re.Match) -> str:
        target = match.group(2) or match.group(3)
        if target in kept and described(match.group(1)) is None:
            return match.group(0).replace(f"![{match.group(1)}]", f"![{kept[target]}]", 1)
        return match.group(0)

    return _PICTURE.sub(put, new) if kept else new


def _picture_lines(block: str) -> list[str]:
    return [match.group(0) for match in _PICTURE.finditer(block)]


def _targets(block: str) -> set[str]:
    return {match.group(2) or match.group(3) for match in _PICTURE.finditer(block)}
_PLACE = re.compile(r"^(Page|Slide) (\d+)")


def _figure_key(ref_id: str, image: str) -> str:
    """A figure's public id: it follows the picture, so describing or reindexing never changes it."""
    return hashlib.sha1("\n".join(("figure", ref_id, image)).encode("utf-8")).hexdigest()[:10]








def _word(value: object) -> object:
    """A label as written by hand: `Transcript ` means `transcript`."""
    return value.strip().lower() if isinstance(value, str) else value


# Words too common to say what a query is about. They are dropped unless the query has nothing else.
_STOP_WORDS = frozenset(
    "a an and are as at be by do does for from how in is it of on or that the this to was what when where "
    "which who why with".split()
)
# How many partial matches to weigh up for each one that may be returned.
_CANDIDATES_PER_RESULT = 5


# A section with next to no text, such as a slide's title page, matches a short query very well and answers nothing.
THIN_CHARS = 40
THIN_WEIGHT = 0.5
# Code is named for what it does, so a starter file for a hash join would come before every lecture on hash joins.
CODE_WEIGHT = 0.6
_CODE_FILE = re.compile(r"\.(?:c|cc|cpp|h|hpp|java|jte|py|js|jsx|ts|tsx|r|rb|go|rs|scala|css|sh|sql|ddl|csv|tsv|json|xml|ya?ml|toml|db)"
                        r"(?:\.txt)?\.md$", re.IGNORECASE)


def search_weight(file: str, body: str) -> float:
    """What a section's search score is multiplied by: less than 1 for text that matches better than it answers."""
    words = re.sub(r"\W+", " ", _FOOTER_NOTE.sub("", _NOT_TEXT.sub("", body))).strip()
    return (THIN_WEIGHT if len(words) < THIN_CHARS else 1) * (CODE_WEIGHT if _CODE_FILE.search(file) else 1)


# How many of every ten results one reference, and one file of it, may have before others get their turn.
_PER_REF, _PER_FILE = 3, 2
# A match scoring less than this share of the best is too weak to take another's place.
_WORTH_A_TURN = 0.5
# How many matches to choose the results from, at least.
_POOL = 100


def _spread(rows: list[tuple[sqlite3.Row, list[str]]], limit: int) -> list[tuple[sqlite3.Row, list[str]]]:
    """Matches, best first, put in an order where one reference or file does not crowd out the others.

    What a reference or file has beyond its share comes after the others' matches, not instead of them, so a topic
    only one covers still fills the results. Rows that hold every word stay ahead of rows that lack some."""
    ordered: list[tuple[sqlite3.Row, list[str]]] = []
    for lacking in (False, True):
        waiting = [(row, missing) for row, missing in rows if bool(missing) == lacking]
        refs: Counter = Counter()
        files: Counter = Counter()
        enough = min((row["rank"] for row, _ in waiting), default=0) * _WORTH_A_TURN  # a rank is below 0, the best lowest
        weak = [entry for entry in waiting if entry[0]["rank"] > enough]
        waiting = [entry for entry in waiting if entry[0]["rank"] <= enough]
        share = 1
        while waiting and len(ordered) < limit:  # ten results at a time, so the first ten are spread whatever the limit
            passed = []
            taken = 0
            for row, missing in waiting:
                ref, file = row["ref_id"], (row["ref_id"], row["file"])
                if taken == 10 or refs[ref] >= _PER_REF * share or files[file] >= _PER_FILE * share:
                    passed.append((row, missing))
                    continue
                refs[ref] += 1
                files[file] += 1
                taken += 1
                ordered.append((row, missing))
            waiting = passed
            share += 1
        ordered += weak
    return ordered[:limit]


def _terms(query: str) -> list[str]:
    words = list(dict.fromkeys(re.findall(r"\w+", query.lower())))
    if not words:
        raise RefsError("the query has no searchable words")
    return [word for word in words if word not in _STOP_WORDS] or words


def _fts_query(terms: list[str], match_all: bool) -> str:
    # Quote every word so punctuation in a natural-language query is never read as FTS syntax.
    return (" AND " if match_all else " OR ").join(f'"{term}"' for term in terms)


# A detail like any other, set by `course refs meta`: a course's first teaching day. Where it is a date, a when that
# is a date is also given as a week of the course (`outline`, `topics`), week 1 being the calendar week it falls in.
STARTS = "starts"
# Details that are a whole number or a date, kept as one, as a course's course.yaml has them (`weeks: 15`). Every
# other detail is kept as written, so a code like 18.10 stays 18.10.
WHOLE_NUMBER_DETAILS = frozenset({"weeks", "year", "edition"})
DATE_DETAILS = frozenset({STARTS})


def typed_detail(key: str, value: object) -> object:
    """A detail as it is kept: a whole-number detail written as digits as a number, a date detail as a date."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if key in WHOLE_NUMBER_DETAILS and re.fullmatch(r"\d+", text):
        return int(text)
    if key in DATE_DETAILS and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) and as_date(text) is not None:
        return as_date(text)
    return value

# Where a reference or one of its files came from, in the same words a course uses: `url`, where it is online (never
# a path on someone's disk), and `original`, the original kept under raw/, linked from the file. Never how it was
# fetched or converted.
ORIGINAL = "original"


def url_of(meta: dict) -> str | None:
    """Where a reference or file is online, if its metadata says."""
    value = meta.get("url")
    return value.strip() if isinstance(value, str) and "://" in value else None


def original_of(meta: dict) -> str | None:
    """The original a file was made from, as its metadata links it (relative to the file)."""
    value = meta.get(ORIGINAL)
    return value.strip() if isinstance(value, str) and value.strip() else None


# Fields of a reference's context.md that the tool itself sets. Every other field is a detail about
# the source, such as a course's institution, code, term or level, that a search can filter on.
RESERVED_FIELDS = frozenset({"type", "id", "kind", "title", "author", "url", "added", "link_only",
                             "part_of", "content", "based_on"})
# Pictures converted to PNG in place, new name -> the name they had, so a figure keeps its id (which follows the
# picture's path) and stays what `course refs use` credited. Kept in media/.renamed.yaml, beside the pictures: the
# tool's bookkeeping, not something a reader of context.md needs.
RENAMED_FILE = ".renamed.yaml"
ROLE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _detail_values(value: object) -> list[str]:
    """A detail as the words a filter matches: each item of a list, in lower case."""
    items = value if isinstance(value, list) else [value]
    return [" ".join(str(item).split()).casefold() for item in items if item is not None and str(item).strip()]


def _detail_pairs(key: str, value: object) -> list[tuple[str, str]]:
    """(field, word) pairs a `--where` filter matches for one detail. A mapping, such as
    grading: {homework: 50}, matches `grading=homework` (the key is there) and `grading.homework=50`."""
    if not isinstance(value, dict):
        return [(key.casefold(), word) for word in _detail_values(value)]
    pairs = []
    for sub, item in value.items():
        pairs += [(key.casefold(), word) for word in _detail_values(sub)]
        pairs += [(f"{key}.{sub}".casefold(), word) for word in _detail_values(item)]
    return pairs


def contents_order(index_text: str) -> list[str]:
    """The text files a reference's index.md lists, in the order it lists them: the reference's own order."""
    from course_copilot.markdown import relative_links

    prefix = f"{TEXT_DIR}/"
    return list(dict.fromkeys(path[len(prefix):] for path in relative_links(index_text) if path.startswith(prefix)))


_PAGE_HEADING = re.compile(r"^## Page (\d+)\s*$", re.MULTILINE)
# What refs/pages.py writes on a page that is an earlier build of a later one; such a page is not a search result.
BUILD_POINTER = "An earlier build of the slide completed on page"
_POINTS_AT = re.compile(BUILD_POINTER + r" (\d+)")


def page_blocks(markdown: str) -> dict[int, str]:
    """A paged text's "## Page N" sections, heading included, by page number."""
    starts = list(_PAGE_HEADING.finditer(markdown))
    return {int(match.group(1)): markdown[match.start():(starts[i + 1].start() if i + 1 < len(starts) else len(markdown))]
            for i, match in enumerate(starts)}


TRANSCRIBED = "transcribed_pages"  # the pages a reader transcribed, as ranges: "1-40, 42"
_FOOTER_NOTE = re.compile(r"^_Footer: [^\n]*_[ \t]*$", re.MULTILINE)


def transcribed_pages(meta: dict) -> set[int]:
    """The pages of a file that were transcribed: `transcribed_pages: 1-40, 42`."""
    pages: set[int] = set()
    value = meta.get(TRANSCRIBED)
    if isinstance(value, list):
        pages |= {int(page) for page in value if str(page).isdigit()}
    elif isinstance(value, (str, int)):
        for part in str(value).split(","):
            if match := re.fullmatch(r"\s*(\d+)\s*(?:[-–]\s*(\d+))?\s*", part):
                first, last = int(match.group(1)), int(match.group(2) or match.group(1))
                pages |= set(range(first, last + 1))
    return pages


def page_ranges(pages: set[int]) -> str:
    """Pages as ranges, for a header a person can read: {1, 2, 3, 5} is "1-3, 5"."""
    out, ordered = [], sorted(pages)
    for page in ordered:
        if out and page == out[-1][1] + 1:
            out[-1][1] = page
        else:
            out.append([page, page])
    return ", ".join(f"{a}-{b}" if a != b else str(a) for a, b in out)


def _set_transcribed(meta: dict, pages: set[int]) -> None:
    meta[TRANSCRIBED] = page_ranges(pages)


def _with_footer_note(block: str, note: str | None) -> str:
    """A page block with its footer note, if any, right under its heading, and no other."""
    block = _FOOTER_NOTE.sub("", block)
    block = re.sub(r"\n{3,}", "\n\n", block)
    if not note:
        return block
    heading, _, rest = block.partition("\n")
    return f"{heading}\n\n{note}\n\n{rest.lstrip(chr(10))}"


def keep_pages(new: str, old: str, pages: list[int]) -> str:
    """`new`, with the given pages as `old` has them: pages someone fixed survive the file being written again."""
    old_blocks, new_blocks = page_blocks(old), page_blocks(new)
    for number in pages:
        if number in old_blocks and number in new_blocks:
            kept = old_blocks[number].rstrip()
            # Notes the tool writes about the page (its footer, how its slide was built up) follow the new reading.
            footer = _FOOTER_NOTE.search(new_blocks[number])
            kept = _with_footer_note(kept, footer.group(0) if footer else None).rstrip()
            kept = re.sub(r"\n+_Built up over pages [^\n]*_", "", kept)
            # And so do the page's pictures: one the new reading shows elsewhere leaves this page. Its
            # description goes with it (carry_descriptions).
            placed = _targets(new_blocks[number])
            for match in list(_PICTURE.finditer(kept)):
                if (match.group(2) or match.group(3)) not in placed and (match.group(2) or match.group(3)) in _targets(new):
                    kept = kept.replace(match.group(0), "", 1)
            kept = re.sub(r"\n{3,}", "\n\n", kept).rstrip()
            have = _targets(kept)
            for line in _picture_lines(new_blocks[number]):
                if (match := _PICTURE.match(line)) and (match.group(2) or match.group(3)) not in have:
                    kept += "\n\n" + line
            note = re.search(r"_Built up over pages [^\n]*_", new_blocks[number])
            if note:
                kept += "\n\n" + note.group(0)
            replacement = kept + ("\n\n" if new_blocks[number].endswith("\n\n") else "\n")
            new = new.replace(new_blocks[number], replacement, 1)
    return new


# Links someone put around a page's own words (`course refs link-text`), listed in the file's header so they
# are put back when the page is transcribed again or the file is added again: [{page, words, to, within}].
ADDED_LINKS = "links"
# A summary someone wrote of a code file (`course refs summarize`), shown above the code under "## Summary", the code
# itself under "## Code", and put back when the file is added again. The text is its one record (summary_in).
_SUMMARY_BLOCK = re.compile(r"## Summary\n\n.*?\n\n## Code\n\n", re.DOTALL)
_OUTLINE_BLOCK = re.compile(r"## Outline\n\n.*?\n\n(?=## \d{1,2}:\d{2})", re.DOTALL)


# A deck's list of its finished slides, at the top of its text: written by the tool between these markers, rebuilt
# whenever the text changes, and kept out of search (it only repeats the slides' titles).
CONTENTS_START, CONTENTS_END = "<!-- slides -->", "<!-- /slides -->"
_CONTENTS_BLOCK = re.compile(re.escape(CONTENTS_START) + r".*?" + re.escape(CONTENTS_END) + r"\n*", re.DOTALL)


def _slide_title(content: str) -> str:
    """A slide's title: its first line of text, without markup, cut short."""
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith(("![", "_Footer:", "_Built up over", UNCHECKED_NOTE)):
            continue
        line = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", line)  # links and pictures read as their words
        line = re.sub(r"[*_`#>]+", "", line).strip(" -:")
        if line:
            return line if len(line) <= 70 else line[:67].rstrip() + "..."
    return ""


# A course holds each lecture video as one text file of its own, role `video`, with the recording's address as its
# `url`: its transcript in sections by start time ("## 12:05"), and above them its outline ("## Outline", written with
# `course refs summarize`), which pairs each part of the lecture with the slide pages it shows:
# `- [12:05](#12-05) What it covers, slides [pp. 25-27](<lecture0.pdf.md#page-25>)`.
# A deck's slide list shows each pairing back, beside the slides it covers, so a reader of the deck finds where they
# are explained aloud. The outline stays the one record of it: the list is rebuilt from it.
VIDEO_ROLE = "video"
_TIMED = re.compile(r"^## \d{1,2}:\d{2}(?::\d{2})?[ \t]*$", re.MULTILINE)
_OUTLINE_PART = re.compile(r"^- \[(\d{1,2}:\d{2}(?::\d{2})?)\]\(<?#([^)>\s]+)>?\)(.*)$", re.MULTILINE)
_SLIDES_LINK = re.compile(r"\[pp?\. (\d+)(?:\s*[-\u2013]\s*(\d+))?\]\(<?([^)>#\s]+)#page-\d+>?\)")
Moments = dict[str, dict[int, list[tuple[str, str]]]]  # deck file -> page -> [(label, link from the deck)], in order


def outline_moments(videos: list[tuple[str, str, str]]) -> Moments:
    """Where lecture videos show a reference's decks' pages, from their outlines. `videos` holds each video file's path
    under text/, title and outline; a part is labelled by the title up to its colon ("Lecture 0") and its time."""
    moments: Moments = {}
    for rel, title, outline in sorted(videos):
        label = title.split(":")[0].strip() or rel
        here = posixpath.dirname(rel)
        for part in _OUTLINE_PART.finditer(outline):
            for slides in _SLIDES_LINK.finditer(part.group(3)):
                deck = posixpath.normpath(posixpath.join(here, unquote(slides.group(3))))
                target = posixpath.relpath(rel, posixpath.dirname(deck) or ".") + "#" + part.group(2)
                moment = (f"{label}, {part.group(1)}", target)
                first = int(slides.group(1))
                pages = moments.setdefault(deck, {})
                for page in range(first, max(first, int(slides.group(2) or first)) + 1):
                    if moment not in pages.setdefault(page, []):
                        pages[page].append(moment)
    return moments


def folder_moments(folder: Path) -> Moments:
    """outline_moments for a reference's folder: its text files with role `video` and an outline."""
    text = folder / TEXT_DIR
    videos = []
    for path in sorted(text.rglob("*.md")) if text.is_dir() else []:
        if path.name.endswith(".pdf.md"):
            continue
        with path.open(encoding="utf-8") as handle:
            head = handle.read(4096)  # the metadata block says whether it is a video: no need to read every file
        if not re.search(r"^role: video[ \t]*$", head, re.MULTILINE):
            continue
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
        if summary := summary_in(body):
            videos.append((path.relative_to(text).as_posix(), str(meta.get("title") or ""), summary))
    return outline_moments(videos)


def deck_contents(markdown: str, moments: dict[int, list[tuple[str, str]]] | None = None) -> str:
    """A paged text with a list of its slides at the top, each linked by page with its title; slides in a row with
    the same title are one entry, and an earlier build of a slide is not listed (its finished page is). Each entry
    ends with the moments of the course's lecture videos that show its slides (`moments`, by page; outline_moments).
    Rebuilt each time the text changes."""
    body = _CONTENTS_BLOCK.sub("", markdown, count=1)
    blocks = page_blocks(body)
    if len(blocks) < 2:
        return body
    moments = moments or {}
    entries: list[list] = []  # [first page, last page, title, moments]: slides in a row with one title are one entry
    shown: dict[int, list] = {}  # an earlier build's moments go to the slide it builds up to
    for number, block in sorted(blocks.items()):
        content = _PAGE_HEADING.sub("", block, count=1)
        if BUILD_POINTER in content:
            target = _POINTS_AT.search(content)
            if target:
                shown.setdefault(int(target.group(1)), []).extend(moments.get(number, []))
            continue
        title = "(a picture)" if "No text on this page" in content else _slide_title(content) or "(no title)"
        if entries and entries[-1][2] == title:
            entries[-1][1] = number
        else:
            entries.append([number, number, title, []])
    for entry in entries:
        for page in range(entry[0], entry[1] + 1):
            for moment in [*shown.get(page, []), *moments.get(page, [])]:
                if moment not in entry[3]:
                    entry[3].append(moment)
    def line(first: int, last: int, title: str, said: list[tuple[str, str]]) -> str:
        pages = f"[p. {first}](#page-{first})" if first == last else f"[pp. {first}-{last}](#page-{first})"
        videos = "; ".join(f"[{label}](<{target}>)" for label, target in said)
        return f"- {pages} {title}" + (f" \u00b7 {videos}" if videos else "")
    lines = [line(*entry) for entry in entries]
    block = "\n".join([CONTENTS_START, "## Slides", "", *lines, CONTENTS_END])
    first = _PAGE_HEADING.search(body)
    return body[:first.start()] + block + "\n\n" + body[first.start():]


def mark_unchecked(markdown: str, transcribed: set[int]) -> str:
    """A paged text with UNCHECKED_NOTE at the top of each page that has words and that no one has transcribed, and
    without it on the pages someone has. A page that only points at a later build, or only says it is a picture,
    has no text to doubt."""
    parts = re.split(r"(^## Page (\d+)[ \t]*$)", markdown, flags=re.MULTILINE)
    if len(parts) < 4:
        return markdown
    out = [parts[0]]
    for i in range(1, len(parts), 3):
        heading, number, content = parts[i], int(parts[i + 1]), parts[i + 2]
        lead = re.match(r"\n*", content).group(0)
        rest = content[len(lead):]
        if rest.startswith(UNCHECKED_NOTE):
            rest = rest[len(UNCHECKED_NOTE):].lstrip("\n")
        words = re.sub(r"!\[[^\]]*\]\([^)]*\)|_Footer:[^\n]*_|_Built up over pages[^\n]*_", "", rest)
        doubtful = (number not in transcribed and BUILD_POINTER not in rest and "No text on this page" not in rest
                    and re.search(r"[A-Za-z0-9]", words))
        if doubtful:
            rest = f"{UNCHECKED_NOTE}\n\n{rest}"
        out += [heading, (lead or "\n\n") + rest if rest else lead]
    return "".join(out)


def broken_pictures(folder: Path) -> list[tuple[str, str]]:
    """Pictures a reference's text shows that lead to no file: (text file, target), from the reference's top."""
    broken = []
    for path in [*(folder / name for name in TOP_FILES), *sorted((folder / TEXT_DIR).rglob("*.md"))]:
        if not path.is_file():
            continue
        # A picture written as an example in code is not shown.
        text = re.sub(r"`[^`\n]*`", "", without_fenced(path.read_text(encoding="utf-8")))
        for match in _PICTURE.finditer(text):
            target = (match.group(2) or match.group(3) or "").strip()
            if not target or "://" in target or target.startswith(("data:", "#")):
                continue
            reached = Path(os.path.normpath(path.parent / unquote(target.split("#")[0])))
            if not reached.is_file():
                broken.append((path.relative_to(folder).as_posix(), target))
    return broken


def mark_unchecked_pages(folder: Path, moments: Moments | None = None, write: bool = True) -> list[str]:
    """Bring every paged text file of a reference up to date with mark_unchecked and its slide list, with the moments
    of its lecture videos (by default those filed inside it, as in a shared library). The files that were out of
    date, from the reference's top; with write=False they are only listed."""
    moments = folder_moments(folder) if moments is None else moments
    stale = []
    text = folder / TEXT_DIR
    for path in sorted(text.rglob("*.pdf.md")) if text.is_dir() else []:
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
        if meta.get("content") != "extracted":
            continue
        marked = deck_contents(mark_unchecked(body, transcribed_pages(meta)), moments.get(path.relative_to(text).as_posix()))
        if marked != body:
            if write:
                path.write_text(frontmatter.join(meta, marked), encoding="utf-8", newline="\n")
            stale.append(path.relative_to(folder).as_posix())
    return stale


def summary_in(body: str) -> str | None:
    """The summary above a code file's code, or the outline above a video's transcript, as with_summary wrote it."""
    title = re.match(r"\s*# [^\n]*\n+", body)
    rest = body[title.end():] if title else body.lstrip()
    if _TIMED.search(body):
        found = re.match(r"## Outline\n\n(.*?)\n\n(?=## \d{1,2}:\d{2})", rest, re.DOTALL)
    else:
        found = re.match(r"## Summary\n\n(.*?)\n\n## Code\n\n", rest, re.DOTALL)
    return found.group(1).strip() if found and found.group(1).strip() else None


def with_summary(markdown: str, summary: str | None) -> str:
    """A code file's text with its summary above the code, or a lecture video's transcript with its outline above the
    transcript's timed sections (any earlier one taken out first), after its title."""
    timed = _TIMED.search(markdown)
    markdown = (_OUTLINE_BLOCK if timed else _SUMMARY_BLOCK).sub("", markdown, count=1)
    if not summary:
        return markdown
    block = f"## Outline\n\n{summary.strip()}\n\n" if timed else f"## Summary\n\n{summary.strip()}\n\n## Code\n\n"
    title = re.match(r"\s*# [^\n]*\n+", markdown)
    return markdown[:title.end()] + block + markdown[title.end():] if title else block + markdown
# A link to a web address, not a picture, its text plain or a picture: [text](https://...), [![alt](img)](<https://...>).
_URL_LINK = re.compile(r"(?<!!)\[((?:[^\[\]]|!\[[^\]]*\]\([^)]*\))*)\]\(\s*(?:<(https?://[^>\s]+)>|(https?://[^)\s]+))"
                       r"(\s+\"[^\"]*\")?\s*\)")
# What words must not be inside when a link is put around them: a link or picture, inline code, a comment.
_TAKEN = re.compile(r"!?\[(?:[^\[\]]|!\[[^\]]*\]\([^)]*\))*\]\([^)]*\)|`[^`\n]*`|<!--.*?-->|<https?://[^>]*>",
                    re.DOTALL)


def url_key(url: str) -> str | None:
    """What a web address names, for matching: no scheme, fragment or trailing slash, host in lower case. A file on
    GitHub has one key, whether the address is its page (/blob/) or the file itself (raw.githubusercontent.com)."""
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None
    view = {"github.com": "(?:blob|raw)/", "raw.githubusercontent.com": ""}.get(parts.netloc.lower())
    if view is not None and (file := re.fullmatch(rf"/([^/]+)/([^/]+)/{view}(?:refs/heads/)?([^/]+)/(.+)", parts.path)):
        return "github.com/{}/{}/blob/{}/{}".format(*file.groups())
    return parts.netloc.lower() + parts.path.rstrip("/") + (f"?{parts.query}" if parts.query else "")


# A work such as a book or paper is filed inside each course that uses it, so a course is whole by itself; two
# courses that use one work each hold a copy. Copies are told apart by id and recognised as one work by these
# details, in this order, or else by the address they came from.
WORK_KEYS = ("doi", "isbn")


def work_key(kind: str, url: str | None, details: dict) -> str | None:
    """What makes two references copies of one work: its DOI or ISBN, or else the page it came from. None for a
    course, which is never a copy of another."""
    if kind == "course":
        return None
    for key in WORK_KEYS:
        if value := str(details.get(key) or "").strip().lower():
            return f"{key}:{re.sub(r'[^0-9x]', '', value) if key == 'isbn' else value}"
    found = url_key(url) if url else None
    return f"url:{found}" if found else None


def _words_pattern(words: str) -> str:
    """The words as a pattern that holds across a line break, where a page wraps them."""
    return r"\s+".join(re.escape(word) for word in words.split())


def link_from(file: str, target: str) -> str:
    """How one text file of a reference writes a link to another (`target` as `course refs show` names it,
    with any #section): relative to its own folder, in <> when the path has spaces."""
    path, _, section = target.partition("#")
    rel = posixpath.relpath(path, posixpath.dirname(file) or ".")
    return link_target(rel + (f"#{section}" if section else ""))


def place_link(text: str, words: str, written: str, within: str | None = None) -> tuple[str, str | None]:
    """`text` with a link to `written` around `words`, and None; or `text` unchanged and why it could not be.

    The words must be there exactly once (inside `within`, which must be there exactly once, when given), and
    not already inside a link, code or a comment. Nothing else changes: the words stay as the page has them.
    """
    if re.search(rf"\[{_words_pattern(words)}\]\(\s*{re.escape(written)}\s*\)", text):
        return text, None  # already there
    start, end = 0, len(text)
    if within:
        found = list(re.finditer(_words_pattern(within), text))
        if len(found) != 1:
            return text, f"\"{within}\" is there {len(found)} times, not once"
        start, end = found[0].span()
    found = [match for match in re.finditer(_words_pattern(words), text[start:end])]
    if len(found) != 1:
        where = f" in \"{within}\"" if within else ""
        return text, f"\"{words}\" is there {len(found)} times{where}, not once; give more of the words around it" + (
            "" if within else ", or --within to say which")
    a, b = start + found[0].start(), start + found[0].end()
    if any(taken.start() < b and a < taken.end() for taken in _TAKEN.finditer(text)):
        return text, f"\"{words}\" is inside a link, a picture, code or a comment"
    return text[:a] + f"[{text[a:b]}]({written})" + text[b:], None


def apply_links(markdown: str, entries: list[dict], file: str) -> tuple[str, list[dict], list[dict]]:
    """`markdown` with each added link put back where it is missing: (markdown, links kept, links that could not be)."""
    kept, lost = [], []
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("words") or not entry.get("to"):
            continue
        to = str(entry["to"])
        written = to if to.startswith("ref:") else link_from(file, to)
        page = entry.get("page")
        if page is not None:
            blocks = page_blocks(markdown)
            if page not in blocks:
                lost.append({**entry, "reason": f"there is no page {page}"})
                continue
            block, problem = place_link(blocks[page], str(entry["words"]), written, entry.get("within"))
            markdown = markdown.replace(blocks[page], block, 1)
        else:
            markdown, problem = place_link(markdown, str(entry["words"]), written, entry.get("within"))
        if problem:
            lost.append({**entry, "reason": problem})
        else:
            kept.append(entry)
    return markdown, kept, lost


def _page_of(heading: str) -> int | None:
    match = re.fullmatch(r"Page (\d+)", heading.split(" > ")[0])
    return int(match.group(1)) if match else None


def is_reference(folder: Path) -> bool:
    """A reference folder holds its context.md, or, if written before there was one, an index.md."""
    return (folder / CONTEXT_FILE).is_file() or (folder / INDEX_FILE).is_file()


def _file_title(text_dir: Path, rel: str) -> str:
    """A text file's title as its metadata gives it, else its name."""
    try:
        title = frontmatter.split((text_dir / rel).read_text(encoding="utf-8"))[0].get("title")
    except (OSError, ValueError):
        title = None
    return str(title or Path(rel).stem)


def stored_outline(folder: Path) -> tuple[list[Unit], list[str]] | None:
    """The units a reference's index.md holds and the files it lists as not placed, or None if it has no units.

    A label that is only the file's own title reads as no label, so a file renamed later shows its new title.
    """
    index = folder / INDEX_FILE
    found = read_outline(index.read_text(encoding="utf-8"), TEXT_DIR) if index.is_file() else None
    if found is None:
        return None
    text_dir = folder / TEXT_DIR
    for unit in found[0]:
        for entry in walk(unit.entries):
            if entry.page is None and entry.title == _file_title(text_dir, entry.file):
                entry.title = None
    return found


def write_index(folder: Path, order: list[str] | None = None, units: list[Unit] | None = None) -> None:
    """Write a reference's index.md, which only the tool writes: a pointer to its context and its text files in order.

    The order is the one given, else the one the file already lists; files it does not name come after,
    by name, and names it lists that are gone are dropped. A reference whose files are put in units
    (`units`, else the ones index.md already holds) keeps them: a file in none goes under the file placed for
    its folder, if any (`attach`), else last, as not placed.
    """
    meta, _ = frontmatter.split((folder / CONTEXT_FILE).read_text(encoding="utf-8"))
    index = folder / INDEX_FILE
    if order is None:
        order = contents_order(index.read_text(encoding="utf-8")) if index.is_file() else []
    text_dir = folder / TEXT_DIR
    present = sorted(path.relative_to(text_dir).as_posix() for path in text_dir.rglob("*.md")) if text_dir.is_dir() else []
    ordered = [rel for rel in dict.fromkeys(order) if rel in present] + [rel for rel in present if rel not in order]
    unplaced: list[str] = []
    if units is None:
        found = stored_outline(folder)
        if found is not None:
            units, unplaced = found
    contents: list[str] = []
    if units is not None:
        units = keep(units, set(present))
        placed = {entry.file for unit in units for entry in walk(unit.entries)}
        unplaced = attach(units, [rel for rel in dict.fromkeys([*unplaced, *ordered])
                                  if rel in present and rel not in placed])
        contents = render_outline(units, unplaced, lambda rel: _file_title(text_dir, rel), TEXT_DIR)
    open_folders: tuple[str, ...] = ()
    for rel in ordered if units is None else []:
        title = _file_title(text_dir, rel)
        # Nest the contents list the way the files are nested, so the homepage mirrors the structure.
        folders = Path(rel).parts[:-1]
        shared = 0
        while shared < min(len(folders), len(open_folders)) and folders[shared] == open_folders[shared]:
            shared += 1
        for level in range(shared, len(folders)):
            contents.append(f"{'  ' * level}- {folders[level]}")
        open_folders = folders
        contents.append(f"{'  ' * len(folders)}- {link(title, f'{TEXT_DIR}/{rel}')}")
    intro = ""
    url = url_of(meta)
    if meta.get("link_only") and url:
        intro = f"The original is not stored here. It is at <{url}>; this reference holds notes on it.\n\n"
    elif url and contents and not any(path.is_file() for path in (folder / RAW_DIR).rglob("*")):
        intro = f"The original is not stored here. It is at <{url}>.\n\n"
    if (folder / CONTEXT_FILE).is_file():
        intro += (f"Start with the [context]({CONTEXT_FILE}): what this is, its details, and how its parts fit "
                  f"together. This page is kept up to date from the others; do not edit it.\n\n")
    if (folder / STYLE_FILE).is_file():
        intro += f"How it is taught: its [teaching style]({STYLE_FILE}).\n\n"
    body = f"# {meta.get('title') or folder.name}\n\n{intro}" + ("## Contents\n\n" + "\n".join(contents) if contents else "")
    index.write_text(frontmatter.join({"type": "reference-index", "ref": meta.get("id") or folder.name},
                                      body.rstrip() + "\n"), encoding="utf-8", newline="\n")


def unviewable_media(folder: Path) -> list[str]:
    """Pictures in a reference's media/ that are not PNG or JPG (or an animated GIF), which may not show everywhere."""
    from course_copilot.refs.images import is_viewable

    media = folder / MEDIA_DIR
    return [path.relative_to(folder).as_posix() for path in sorted(media.rglob("*")) if media.is_dir()
            and path.is_file() and not path.name.startswith(".") and not is_page_image(path.as_posix())
            and not is_viewable(path.name, path.read_bytes() if path.suffix.lower() == ".gif" else None)]


def _markdown_files(folder: Path) -> list[Path]:
    text = sorted((folder / TEXT_DIR).rglob("*.md")) if (folder / TEXT_DIR).is_dir() else []
    return [*(folder / name for name in TOP_FILES if (folder / name).is_file()), *text]


def _renamed_file(folder: Path) -> dict[str, str]:
    path = folder / MEDIA_DIR / RENAMED_FILE
    if not path.is_file():
        return {}
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(new): str(old) for new, old in data.items()} if isinstance(data, dict) else {}


def _write_renamed_file(folder: Path, renamed: dict[str, str]) -> None:
    import yaml

    path = folder / MEDIA_DIR / RENAMED_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    note = ("# Written by course refs: pictures converted in place, new path -> the path they had, so each keeps its "
            "figure id. Do not edit.\n")
    path.write_text(note + yaml.safe_dump(dict(sorted(renamed.items())), sort_keys=False, allow_unicode=True),
                    encoding="utf-8", newline="\n")


def renamed_media(folder: Path) -> dict[str, str]:
    """Pictures converted in place: new path -> the path they had, from media/.renamed.yaml, so a figure keeps its id."""
    return _renamed_file(folder)


def convert_media(folder: Path) -> dict:
    """Make a reference's pictures PNG or JPG in place: each other one becomes a PNG of the same pixels.

    Every picture link to it in the reference's text follows the new name, its alt text (any description) kept,
    and media/.renamed.yaml records the old name so the figure keeps its id. One no converter can read stays as it is.
    """
    from course_copilot.refs.images import kind, to_png

    converted, unreadable = [], []
    moves: dict[str, str] = {}  # old path -> new path, from the reference's top
    for old in unviewable_media(folder):
        path = folder / old
        data = path.read_bytes()
        suffix = kind(data)  # a PNG or JPG under another name is only renamed
        png = data if suffix else to_png(data)
        if png is None:
            unreadable.append(old)
            continue
        suffix = suffix or "png"
        stem = posixpath.splitext(old)[0]
        new, number = f"{stem}.{suffix}", 1
        while (folder / new).exists() and (folder / new).read_bytes() != png:
            number += 1  # another picture has the name already
            new = f"{stem}-{number}.{suffix}"
        (folder / new).write_bytes(png)
        path.unlink()
        moves[old] = new
        converted.append({"from": old, "to": new})
    if not moves:
        return {"converted": [], **({"not_converted": unreadable} if unreadable else {})}
    _relink(folder, moves)
    _record_moves(folder, moves)
    return {"converted": converted, **({"not_converted": unreadable} if unreadable else {})}


def _shown(folder: Path, path: Path, match: re.Match) -> str | None:
    """The picture a link in `path` shows, as a path from the reference's top, or None for one outside it."""
    target = match.group(2) or match.group(3)
    if "://" in target:
        return None
    reached = Path(os.path.normpath(path.parent / unquote(target)))
    return reached.relative_to(folder).as_posix() if reached.is_relative_to(folder) else None


def _relink(folder: Path, moves: dict[str, str], alts: dict[str, str] | None = None) -> None:
    """Point every picture link in the reference's text at the picture's new path (`moves`, old -> new, from the
    reference's top), keeping its alt text, and any description in it; a picture in `alts` gets that alt text."""
    for path in _markdown_files(folder):
        text = path.read_text(encoding="utf-8")
        base = path.parent

        def follow(match: re.Match) -> str:
            shown = _shown(folder, path, match)
            new = moves.get(shown or "")
            whole, offset = match.group(0), match.start()
            if new is not None:
                written = link_target(posixpath.relpath(new, base.relative_to(folder).as_posix() or "."))
                start, end = match.span(2) if match.group(2) else match.span(3)
                if match.group(2):
                    whole = whole[:start - offset - 1] + written + whole[end - offset + 1:]
                else:
                    whole = whole[:start - offset] + written + whole[end - offset:]
            alt = (alts or {}).get(new or shown or "")
            if alt is not None and alt != match.group(1):
                whole = whole.replace(f"![{match.group(1)}]", f"![{alt}]", 1)
            return whole

        changed = _PICTURE.sub(follow, text)
        if changed != text:
            path.write_text(changed, encoding="utf-8", newline="\n")


def _record_moves(folder: Path, moves: dict[str, str], merged: set[str] = frozenset()) -> None:
    """Record in media/.renamed.yaml the name each moved picture had, so its figure keeps its id; a picture `merged`
    into another (a copy of it) has no figure of its own any more, and its record goes."""
    renamed = renamed_media(folder)
    for old, new in moves.items():
        first = renamed.pop(old, old)  # converted twice, it still answers to its first name
        if old not in merged:
            renamed[new] = first
    if renamed or (folder / MEDIA_DIR / RENAMED_FILE).is_file():
        _write_renamed_file(folder, renamed)


def slim_media(folder: Path, dry_run: bool = False) -> dict:
    """Keep one copy of each picture in a reference's media/, and none larger than it needs to be.

    Pictures with the same bytes become one file, the first by path, and every link points at it. Each picture is
    then as `images.slimmed` keeps it: no side over 1600 pixels, a large photo stored as PNG made a JPG. Links
    follow, keeping their alt text; where copies of one picture were described differently, every link takes one
    description: any but "decorative" first, then the kept copy's own, then the first found; the others are reported
    under `descriptions_dropped`.
    With `dry_run`, nothing is written and the result says what would be saved.
    """
    from course_copilot.refs.images import slimmed

    media = folder / MEDIA_DIR
    pictures = sorted(path for path in media.rglob("*") if path.is_file() and not path.name.startswith(".")
                      and not is_page_image(path.as_posix())) if media.is_dir() else []
    before = sum(path.stat().st_size for path in pictures)

    def viewable_page(path: Path) -> bool:
        """Whether the document a picture came from (media/<its source>/...) can be looked at as pages in raw/."""
        source = path.parent.relative_to(media).as_posix()
        raw = folder / RAW_DIR
        return (source.lower().endswith(".pdf") and (raw / source).is_file()) or (
            source != "." and (raw / (posixpath.splitext(source)[0] + ".pdf")).is_file())

    # The copy kept is one whose page can be looked at, then the first by path, so its figure keeps its page view.
    pictures.sort(key=lambda path: (not viewable_page(path), path))
    # Copies first: a picture's copies are slimmed once, as one.
    kept: dict[str, str] = {}  # digest -> the copy kept
    merged: dict[str, str] = {}  # a copy -> the one kept
    for path in pictures:
        rel = path.relative_to(folder).as_posix()
        digest = hashlib.sha1(path.read_bytes()).hexdigest()
        if digest in kept:
            merged[rel] = kept[digest]
        else:
            kept[digest] = rel
    shrunk, moves = [], dict(merged)
    after = 0
    for rel in kept.values():
        data = (folder / rel).read_bytes()
        result = slimmed(posixpath.basename(rel), data)
        if result is None:
            after += len(data)
            continue
        name, smaller = result
        new = posixpath.join(posixpath.dirname(rel), name)
        number = 1
        while new != rel and ((folder / new).exists() or new in moves.values()):
            number += 1  # another picture has the name already
            stem, suffix = posixpath.splitext(name)
            new = posixpath.join(posixpath.dirname(rel), f"{stem}-{number}{suffix}")
        after += len(smaller)
        shrunk.append({"picture": rel, **({"to": new} if new != rel else {}), "from_kb": len(data) // 1000,
                       "to_kb": len(smaller) // 1000})
        if not dry_run:
            (folder / new).write_bytes(smaller)
            if new != rel:
                (folder / rel).unlink()
        if new != rel:
            moves[rel] = new
            for copy, original in merged.items():
                if original == rel:
                    moves[copy] = new

    # One picture, one description: the copies' links take the kept copy's, or the first there is.
    copied = set(merged) | set(merged.values())
    own_alts: dict[str, set[str]] = {}
    descriptions: dict[str, list[str]] = {}  # the copy kept -> its descriptions, its own links' first
    for path in _markdown_files(folder) if merged else []:
        for match in _PICTURE.finditer(path.read_text(encoding="utf-8")):
            shown = _shown(folder, path, match)
            if shown not in copied or described(match.group(1)) is None:
                continue
            found = descriptions.setdefault(merged.get(shown, shown), [])
            if match.group(1) in found:
                continue
            if shown in merged:
                found.append(match.group(1))
            else:
                found.insert(sum(1 for alt in found if alt in own_alts.get(shown, ())), match.group(1))
                own_alts.setdefault(shown, set()).add(match.group(1))
    for found in descriptions.values():
        found.sort(key=lambda alt: is_decorative(described(alt)))  # a description says more than "decorative"
    alts = {moves.get(original, original): found[0] for original, found in descriptions.items()}
    dropped = [{"picture": moves.get(original, original), "kept": described(found[0]),
                "dropped": [described(alt) for alt in found[1:]]}
               for original, found in descriptions.items() if len(found) > 1]

    if not dry_run:
        for copy in merged:
            (folder / copy).unlink()
        for path in sorted(media.rglob("*"), key=lambda path: -len(path.parts)) if merged else []:
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()  # a folder whose pictures were all copies
        if moves or alts:
            _relink(folder, moves, alts)
            _record_moves(folder, moves, set(merged))
    spread = 0 if dry_run else spread_descriptions(folder)
    return {"merged": [{"copy": copy, "into": moves.get(original, original)} for copy, original in merged.items()],
            "shrunk": shrunk, "media_mb_before": round(before / 1e6, 2),
            "media_mb_after": round((after if pictures else 0) / 1e6, 2),
            "saved_mb": round((before - after) / 1e6, 2) if pictures else 0,
            **({"descriptions_dropped": dropped} if dropped else {}),
            **({"descriptions_copied": spread} if spread else {}), **({"dry_run": True} if dry_run else {})}





def spread_descriptions(folder: Path, pictures: set[str] | None = None) -> int:
    """Give a picture's description to every other place that shows it with no words at all. A slide deck that
    repeats another's slides shows the same pictures, and a description is written where one was looked at. Only
    `pictures` (as media/...), if given. Returns how many links took one."""
    texts = {path: path.read_text(encoding="utf-8") for path in _markdown_files(folder)}
    alts: dict[str, str] = {}
    for path, text in texts.items():
        for match in _PICTURE.finditer(text):
            shown = _shown(folder, path, match)
            if shown and (pictures is None or shown in pictures) and (words := described(match.group(1))) is not None:
                if shown not in alts or (is_decorative(described(alts[shown])) and not is_decorative(words)):
                    alts[shown] = match.group(1)
    filled = 0
    for path, text in texts.items():
        def fill(match: re.Match) -> str:
            nonlocal filled
            alt = None if match.group(1).strip() else alts.get(_shown(folder, path, match))
            if alt is None:
                return match.group(0)
            filled += 1
            return match.group(0).replace(f"![{match.group(1)}]", f"![{alt}]", 1)

        new = _PICTURE.sub(fill, text)
        if new != text:
            path.write_text(new, encoding="utf-8", newline="\n")
    return filled


def kind_folders_in(parent: Path) -> list[Path]:
    """The kind folders (courses/, videos/) directly inside a library folder, or inside a reference's folder,
    where a shared library files the references that are part of it (courses/<id>/videos/<lecture>)."""
    kinds = [parent / name for name in dict.fromkeys(KIND_FOLDERS.values())]
    return [folder for folder in kinds if folder.is_dir() and not is_reference(folder)]


def without_parts(folder: Path):
    """A copytree ignore that leaves out the parts filed inside a reference's folder: each is a reference of its own."""
    folder = folder.resolve()

    def ignore(directory: str, names: list[str]) -> set[str]:
        ignored = {name for name in names if name.startswith(DB_NAME)}
        if Path(directory).resolve() == folder:
            ignored |= {kind.name for kind in kind_folders_in(folder)}
        return ignored
    return ignore


def _containers(root: Path) -> list[Path]:
    """Where a library's reference folders can be: the library folder itself, its kind folders (courses/, books/),
    and the kind folders inside a filed reference, which hold its parts (courses/<id>/videos/)."""
    if not root.is_dir():
        return []
    found = [root]
    pending = kind_folders_in(root)
    while pending:
        container = pending.pop(0)
        found.append(container)
        for folder in sorted(container.iterdir()):
            if folder.is_dir() and ID_PATTERN.match(folder.name) and is_reference(folder):
                pending += kind_folders_in(folder)
    return found


def _ref_folders(root: Path) -> list[Path]:
    """The reference folders in a library folder: directly inside it, inside one of its kind folders, or filed as
    a part inside another reference's folder."""
    found = [p for container in _containers(root) for p in container.iterdir()
             if p.is_dir() and ID_PATTERN.match(p.name) and is_reference(p)]
    return sorted(found, key=lambda p: (p.name, len(p.parts)))


def _misnamed(root: Path) -> list[dict]:
    """Folders that hold an index.md but whose name cannot be a reference id, so they are never indexed."""
    return [{"ref": p.name, "reason": f"{p}: a reference's folder name is its id, so it must be lowercase letters, "
                                      f"digits and hyphens; rename the folder", "still_searchable": False}
            for container in _containers(root) for p in sorted(container.iterdir())
            if p.is_dir() and not ID_PATTERN.match(p.name) and is_reference(p)]


def _stamp(root: Path) -> str:
    """Changes whenever a reference's text in a library folder is added, removed or edited."""
    digest = hashlib.sha1()
    for folder in _ref_folders(root):
        files = [folder / INDEX_FILE, *sorted((folder / TEXT_DIR).rglob("*.md"))]
        files += [folder / name for name in TOP_FILES if (folder / name).is_file()]
        for path in files:
            stat = path.stat()
            digest.update(f"{path.relative_to(root).as_posix()}\n{stat.st_mtime_ns}\n{stat.st_size}\n".encode("utf-8"))
    return digest.hexdigest()


# A link from one reference to another, by id: [Lohr, ch. 2](ref:lohr-sampling). Ids, not paths, so
# the link holds whichever library each reference is in, and wherever a library is served from.
# After a '#', a file as `course refs show` names it, and optionally a section of it by its heading:
# [HW3](ref:uw-cse344-25wi#hw3-aggregation-and-grouping.md), [Lohr, p. 42](ref:lohr-sampling#book.pdf.md/page-42).
REF_LINK = re.compile(r"\]\(\s*<?ref:([a-z0-9][a-z0-9-]*)(?:#([^)>\s]*))?>?(?:\s+\"[^\"]*\")?\s*\)")
# A link from one of a reference's own text files to another: [HW3](hw3.md), [p. 42](<slides.pdf.md#page-42>).
_FILE_LINK = re.compile(r"\]\(\s*(?:<([^>]+\.md)(?:#([^>]*))?>|([^)\s<>:]+\.md)(?:#([^)\s]*))?)(?:\s+\"[^\"]*\")?\s*\)")
# Where the catalogue entry, the searchable record of a reference's own metadata, says it comes from.
CATALOGUE_FILE = INDEX_FILE
CATALOGUE_HEADING = "Catalogue entry"


def ref_links(body: str) -> list[tuple[str, str]]:
    """(target id, the line it is on) for each link to another reference in some markdown."""
    return [(target, line) for target, _fragment, line in links_in(body)]


def _retarget(text: str, at: str, old: str, new: str) -> str:
    """`text`, a markdown file at `at` (from a reference's top), with its links to `old` pointing at `new` instead
    (both from the reference's top), any section kept, each written from where the file sits."""
    base = posixpath.dirname(at)

    def follow(match: re.Match) -> str:
        bracketed = match.group(1) is not None
        path, section = (match.group(1), match.group(2)) if bracketed else (match.group(3), match.group(4))
        if path.startswith(("ref:", "/")) or "://" in path:
            return match.group(0)
        if posixpath.normpath(posixpath.join(base, unquote(path))) != old:
            return match.group(0)
        written = posixpath.relpath(new, base or ".")
        whole = match.group(0)
        start = whole.index(path)
        return whole[:start] + (written if bracketed else quote(written)) + whole[start + len(path):]

    return _FILE_LINK.sub(follow, text)


def unlink_to(text: str, at: str, old: str, url: str) -> str:
    """`text`, a markdown file at `at`, with its links to `old` (from the reference's top) leading to `url` instead:
    the address a dropped file came from."""
    base = posixpath.dirname(at)

    def follow(match: re.Match) -> str:
        bracketed = match.group(1) is not None
        path = match.group(1) if bracketed else match.group(3)
        if path.startswith(("ref:", "/")) or "://" in path or posixpath.normpath(posixpath.join(base, unquote(path))) != old:
            return match.group(0)
        return f"]({url})"

    return _FILE_LINK.sub(follow, text)


def links_in(body: str, file: str | None = None) -> list[tuple[str | None, str, str]]:
    """(target id, fragment, the line it is on) for each link in some markdown.

    With `file`, the path of the markdown under text/, links to the reference's own text files count
    too: their target is None and their fragment is the file they reach, from text/, then any section.
    A link that climbs out of text/ is kept as written, so a check can report it.
    """
    found = []
    for line in body.splitlines():
        shown = " ".join(line.split())
        for match in REF_LINK.finditer(line):
            found.append((match.group(1), unquote(match.group(2) or ""), shown))
        if file is None:
            continue
        for match in _FILE_LINK.finditer(line):
            path, section = (match.group(1), match.group(2)) if match.group(1) else (match.group(3), match.group(4))
            if path.startswith(("ref:", "/")) or "://" in path:
                continue
            reached = posixpath.normpath(posixpath.join(posixpath.dirname(file), unquote(path)))
            if reached == f"../{INDEX_FILE}":
                continue  # the reference's own homepage
            if reached.startswith(f"../{TEXT_DIR}/"):
                reached = reached[len(TEXT_DIR) + 4:]  # written from the reference's top, as context.md is
            elif reached in {f"../{name}" for name in TOP_FILES}:
                reached = reached[3:]
            found.append((None, reached + (f"/{unquote(section)}" if section else ""), shown))
    return found


_LEAD = re.compile(r"^(?:(?:[-*+>]|\d+[.)])\s+)*[*_]*(\w+)")


def lead_word(line: str) -> str | None:
    """The first word of a line, after any list marker or emphasis, in lower case: `required` for
    "- Required: [Lohr](ref:lohr)". None when the line starts with something else, such as the link itself."""
    found = _LEAD.match(line.strip())
    return found.group(1).casefold() if found else None


def heading_slug(heading: str) -> str:
    """How a link names a section: its heading's last part, lowercase, words joined by hyphens ("Page 42" -> page-42)."""
    last = heading.split(" > ")[-1]
    return re.sub(r"[^\w]+", "-", last.casefold()).strip("-")


def _catalogue(meta: dict, details: dict) -> str:
    """A reference's metadata as text, so a search for its title, author or details finds it."""
    lines = [f"Title: {meta['title']}", f"Kind: {meta['kind']}"]
    if meta.get("author"):
        lines.append(f"Author: {meta['author']}")
    for key, value in details.items():
        if isinstance(value, dict):
            shown = ", ".join(f"{sub}: {item}" for sub, item in value.items())
        else:
            shown = ", ".join(str(item) for item in value) if isinstance(value, list) else str(value)
        lines.append(f"{key.replace('_', ' ').capitalize()}: {shown}")
    if meta.get("part_of"):
        lines.append(f"Part of: {meta['part_of']}")
    return "\n".join(lines)


def _where_sql(where: dict[str, str] | None, uses: str | None = None,
               uses_as: str | None = None) -> tuple[str, dict]:
    """SQL that keeps references whose details match every `field=value` given, ignoring case,
    and, with `uses`, only references that link to that one: with `uses_as`, from a line whose first word is that."""
    clause, params = "", {}
    if uses_as and not uses:
        raise RefsError("--uses-as narrows --uses; give the reference with --uses too")
    if uses:
        clause += " AND r.id IN (SELECT ref_id FROM ref_links WHERE target = :uses AND ref_id != target"
        clause += " AND lead = :uses_as)" if uses_as else ")"
        params["uses"] = uses.strip().lower()
        if uses_as:
            params["uses_as"] = uses_as.strip().casefold()
    for number, (key, value) in enumerate((where or {}).items()):
        clause += (f" AND r.id IN (SELECT ref_id FROM ref_details WHERE key = :wk{number} AND value = :wv{number})")
        params[f"wk{number}"] = key.casefold()
        params[f"wv{number}"] = " ".join(str(value).split()).casefold()
    return clause, params


class Library:
    """A person's own library, writable, searched together with any shared libraries, which are read-only.

    The search index lives in the own library's folder and covers both. A reference in the
    own library hides a shared one with the same id, so a copy can be changed before it is
    shared back.
    """

    def __init__(self, root: Path, shared: list[SharedLibrary] | None = None):
        self.root = root
        self._page_counts: dict[Path, int] = {}
        self.unreadable_shared: list[dict] = []
        # Links put around a file's words that its new text no longer has the words for, as it was written again.
        self.links_lost: list[dict] = []
        if shared is None:
            shared, self.unreadable_shared = discover()
        self.shared = shared
        self._shared_dirs: dict[str, tuple[str, Path]] = {}
        for library in shared:
            for folder in _ref_folders(library.path):
                self._shared_dirs.setdefault(folder.name, (library.name, folder))
        root.mkdir(parents=True, exist_ok=True)
        # The library can be kept in git; the index is derived and rebuilt from the files, so it stays out.
        ignore = root / ".gitignore"
        if not ignore.exists():
            with open(ignore, "w", encoding="utf-8", newline="\n") as f:
                f.write(f"{DB_NAME}\n{DB_NAME}-*\n")
        self._connect()
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            self.db.executescript(SCHEMA)
        elif version != SCHEMA_VERSION:
            # An index written by another version of this tool. It is derived data: rebuild it.
            self.db.close()
            (root / DB_NAME).unlink()
            self._connect()
            self.db.executescript(SCHEMA)
            self.reindex()
        self._refresh_shared()

    def _refresh_shared(self) -> None:
        """Bring the index up to date with the shared libraries, which change when their plugin updates."""
        stored = {row["name"]: row["stamp"] for row in self.db.execute("SELECT name, stamp FROM libraries")}
        current = {library.name: _stamp(library.path) for library in self.shared}
        # A shared reference that moved (its plugin was updated into a new folder), or one that an own
        # copy now hides or no longer hides. Hand edits to the own library wait for `course refs reindex`.
        moved = any(row["library"] != self.library_of(row["id"])
                    or (row["library"] != OWN and row["dir"] != str(self.ref_dir(row["id"])))
                    for row in self.db.execute("SELECT id, library, dir FROM refs"))
        if stored == current and not moved:
            return
        self.reindex()
        with self.db:
            self.db.execute("DELETE FROM libraries")
            self.db.executemany("INSERT INTO libraries (name, stamp) VALUES (?, ?)", current.items())

    def _connect(self) -> None:
        self.db = sqlite3.connect(self.root / DB_NAME)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")

    def __enter__(self) -> "Library":
        return self

    def __exit__(self, *exc) -> None:
        self.db.close()

    # ---- files: the source of truth -------------------------------------------------

    def ref_dir(self, ref_id: str) -> Path:
        """Where a reference's folder is: in the own library if it is there, else in a shared one."""
        own = self._own_dir(ref_id)
        if not is_reference(own) and ref_id in self._shared_dirs:
            return self._shared_dirs[ref_id][1]
        return own

    def _own_dir(self, ref_id: str) -> Path:
        # Checked here so an id can never point outside the library folder.
        if not ID_PATTERN.match(ref_id):
            raise RefsError(f"'{ref_id}' is not a valid reference id (lowercase letters, digits and hyphens)")
        return self.root / ref_id

    def library_of(self, ref_id: str) -> str:
        """`own`, or the name of the shared library the reference comes from."""
        if not is_reference(self._own_dir(ref_id)) and ref_id in self._shared_dirs:
            return self._shared_dirs[ref_id][0]
        return OWN

    def writable(self, ref_id: str) -> Path:
        """The folder of a reference that may be changed here: one in the own library."""
        library = self.library_of(ref_id)
        if library != OWN:
            raise RefsError(
                f"'{ref_id}' is in the shared library '{library}', which is read-only here. To change it, copy it "
                f"into your own library with `course refs copy {ref_id}`, change the copy, and share it back "
                f"with `course refs share {ref_id}` from a checkout of the shared library's repo"
            )
        return self._own_dir(ref_id)

    def copy(self, ref_id: str) -> dict:
        """Copy a reference from a shared library into the own library, where it can be changed."""
        library = self.library_of(ref_id)
        if library == OWN:
            raise RefsError(f"'{ref_id}' is already in your own library" if self.has_files(ref_id)
                            else f"no reference with id '{ref_id}'; `course refs list` shows what is in the library")
        target = self._own_dir(ref_id)
        shutil.copytree(self.ref_dir(ref_id), target, ignore=without_parts(self.ref_dir(ref_id)))
        return {"ref": ref_id, "copied_from": library, "path": str(target), "sections": self.index(ref_id),
                "note": f"Your copy hides the one in '{library}' until you remove it with `course refs remove {ref_id}`."}

    def exists(self, ref_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM refs WHERE id = ?", (ref_id,)).fetchone() is not None

    def has_files(self, ref_id: str) -> bool:
        return is_reference(self.ref_dir(ref_id))

    def write(self, meta: dict, documents: list[Document], raw: list[tuple[str, Path | bytes]],
              media: list[tuple[str, bytes]] = (), context: str = "", based_on: str | None = None) -> Path:
        """Write a reference's folder: originals, pictures, markdown text, its context.md and the index.md listing it."""
        # Whoever calls has claimed the id. It may be a shared reference's, whose copy here this replaces.
        folder = self._own_dir(meta["id"])
        folder.mkdir(parents=True, exist_ok=True)
        self._copy(folder, raw, media)
        for doc in documents:
            self._write_document(folder, doc, meta["id"])
        fields = {"type": "reference", **meta, "content": "described"}
        if based_on or context:
            fields["based_on"] = based_on  # left blank until someone says what the context was written from
        (folder / CONTEXT_FILE).write_text(frontmatter.join(fields, context), encoding="utf-8", newline="\n")
        write_index(folder, [doc.path for doc in documents])
        return folder

    def video_moments(self, ref_id: str) -> Moments:
        """folder_moments for a reference here: where its lecture videos show its decks' pages."""
        return folder_moments(self.ref_dir(ref_id))

    def refresh_decks(self, ref_id: str) -> list[str]:
        """Rebuild a reference's slide lists after the outline of one of its lecture videos changed."""
        return mark_unchecked_pages(self.writable(ref_id))

    def write_context(self, ref_id: str, markdown: str, based_on: str | None) -> Path:
        """Replace the body of a reference's context.md, what to know about it, keeping its metadata."""
        folder = self.writable(ref_id)
        path = folder / CONTEXT_FILE
        meta, _ = frontmatter.split(path.read_text(encoding="utf-8"))
        meta["content"] = "described"
        if based_on:
            meta["based_on"] = based_on
        else:
            meta.pop("based_on", None)
        path.write_text(frontmatter.join(meta, markdown), encoding="utf-8", newline="\n")
        write_index(folder)
        return path

    def write_style(self, ref_id: str, markdown: str, based_on: str, title: str | None = None) -> Path:
        """Write a reference's style.md, how the course is taught, beside its context.md; keep its title if not given."""
        folder = self.writable(ref_id)
        path = folder / STYLE_FILE
        old = frontmatter.split(path.read_text(encoding="utf-8"))[0] if path.is_file() else {}
        reference = frontmatter.split((folder / CONTEXT_FILE).read_text(encoding="utf-8"))[0]
        title = title or old.get("title") or f"Teaching style: {reference.get('title') or ref_id}"
        meta = {"type": "reference-style", "ref": ref_id, "title": title, "content": "described",
                "based_on": based_on, "role": STYLE_ROLE}
        path.write_text(frontmatter.join(meta, markdown), encoding="utf-8", newline="\n")
        write_index(folder)
        return path

    def _copy(self, folder: Path, raw: list[tuple[str, Path | bytes]], media: list[tuple[str, bytes]]) -> None:
        for base, files in ((RAW_DIR, raw), (MEDIA_DIR, media)):
            for rel, source in files:
                dest = folder / base / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(source, bytes):
                    dest.write_bytes(source)
                else:
                    shutil.copyfile(source, dest)

    def _write_document(self, folder: Path, doc: Document, ref_id: str) -> dict:
        dest = folder / TEXT_DIR / doc.path
        dest.parent.mkdir(parents=True, exist_ok=True)
        depth = len(Path(doc.path).parts)  # text/ plus any subfolders
        doc_meta = {"type": "reference-text", "ref": ref_id, "title": doc.title or Path(doc.path).stem,
                    "content": doc.content}
        if doc.content == "described":
            doc_meta["based_on"] = doc.based_on  # left blank until someone fills the file in
        # Where it came from, never how it was fetched or converted: where it is online and the original kept.
        if doc.url or (doc.source and "://" in doc.source):
            doc_meta["url"] = doc.url or doc.source
        if doc.source and "://" not in doc.source:
            doc_meta[ORIGINAL] = "../" * depth + f"{RAW_DIR}/{doc.source}"
        doc_meta.update(doc.meta or {})
        markdown = doc.markdown
        if dest.is_file():
            try:
                old_meta, old_body = frontmatter.split(dest.read_text(encoding="utf-8"))
            except ValueError:
                old_meta, old_body = {}, ""
            if "role" not in doc_meta and old_meta.get("role"):
                doc_meta["role"] = old_meta["role"]  # a file written again keeps the role someone gave it
            if ASSESSMENT not in doc_meta and old_meta.get(ASSESSMENT):
                doc_meta[ASSESSMENT] = old_meta[ASSESSMENT]  # and when it is released, due and how it counts
            corrected = transcribed_pages(old_meta)
            if corrected:
                markdown = keep_pages(markdown, old_body, sorted(corrected))  # and the pages someone fixed
                _set_transcribed(doc_meta, corrected)
            # and what someone said its pictures show, also under the new names a page's pictures can get
            markdown = carry_descriptions(markdown, _renamed_pictures(folder, dest, old_body, markdown))
            added = old_meta.get(ADDED_LINKS)
            if isinstance(added, list) and added and doc.content == "extracted":
                # and the links someone put around its words
                markdown, kept, lost = apply_links(markdown, added, doc.path)
                if kept:
                    doc_meta[ADDED_LINKS] = kept
                self.links_lost += [{"file": doc.path, **entry} for entry in lost]
            summary = summary_in(old_body)
            if summary and doc.content == "extracted":
                markdown = with_summary(markdown, summary)  # and the summary someone wrote of it
        if doc.path.endswith(".pdf.md") and doc.content == "extracted":
            markdown = mark_unchecked(markdown, transcribed_pages(doc_meta))  # say which pages no one has checked
            markdown = deck_contents(markdown, self.video_moments(ref_id).get(doc.path))  # and list its slides at the top
        dest.write_text(frontmatter.join(doc_meta, markdown), encoding="utf-8", newline="\n")
        return doc_meta

    def add_document(self, ref_id: str, doc: Document) -> Path:
        """Add or replace one text file in an existing reference and list it in index.md: last if new."""
        folder = self.writable(ref_id)
        order = contents_order((folder / INDEX_FILE).read_text(encoding="utf-8"))
        self._write_document(folder, doc, ref_id)
        if doc.path not in order:
            order.append(doc.path)
        write_index(folder, order)
        return folder / TEXT_DIR / doc.path

    def add_files(self, ref_id: str, documents: list[Document], raw: list[tuple[str, Path | bytes]],
                  media: list[tuple[str, bytes]] = ()) -> None:
        """Add more sources to an existing reference: originals, pictures and text."""
        self._copy(self.writable(ref_id), raw, media)
        for doc in documents:
            self.add_document(ref_id, doc)

    def text_files(self, ref_id: str) -> set[str]:
        """Paths under text/ that the reference already has."""
        text_dir = self.ref_dir(ref_id) / TEXT_DIR
        return {path.relative_to(text_dir).as_posix() for path in text_dir.rglob("*.md")} if text_dir.is_dir() else set()

    def _read_meta(self, ref_id: str) -> dict:
        folder = self.ref_dir(ref_id)
        path = folder / CONTEXT_FILE
        try:
            meta, _ = frontmatter.split(path.read_text(encoding="utf-8"))
            index = folder / INDEX_FILE
            meta["_order"] = contents_order(index.read_text(encoding="utf-8")) if index.is_file() else []
        except (OSError, ValueError) as exc:
            raise RefsError(f"{path}: {exc}") from exc
        missing = [key for key in ("id", "kind", "title", "added") if not meta.get(key)]
        if missing:
            raise RefsError(f"{path}: missing metadata: {', '.join(missing)}")
        if meta["id"] != ref_id:
            raise RefsError(f"{path}: id '{meta['id']}' does not match its folder name '{ref_id}'")
        meta["kind"] = _word(meta["kind"])
        if meta["kind"] not in KINDS:
            raise RefsError(f"{path}: kind must be one of {', '.join(KINDS)}")
        return meta

    # ---- index: derived from the files ----------------------------------------------

    def index(self, ref_id: str, skipped: list[dict] | None = None) -> int:
        """(Re)build the search index for one reference from its files. Returns the section count.

        A text file that cannot be trusted as labelled is left out and described in `skipped`;
        the rest of the reference is still indexed.
        """
        meta = self._read_meta(ref_id)
        text_dir = self.ref_dir(ref_id) / TEXT_DIR
        sections = []  # (section, content label, based_on, url, role, what the file is)
        links = []  # (file, heading, target, fragment, line)
        figures = []  # (file, figure, image path under the reference, url)
        files = []  # (file, title, role)
        # The reference's order is the order its index.md lists its files in; any it does not list come after.
        listed = {rel: number for number, rel in enumerate(meta["_order"])}
        paths = sorted(text_dir.rglob("*.md")) if text_dir.is_dir() else []
        paths.sort(key=lambda path: (listed.get(path.relative_to(text_dir).as_posix(), len(listed)),
                                     path.relative_to(text_dir).as_posix()))
        entries = [(path.relative_to(text_dir).as_posix(), path) for path in paths]
        top = [(name, self.ref_dir(ref_id) / name) for name in TOP_FILES]
        entries[:0] = [(name, path) for name, path in top if path.is_file()]
        top_paths = {path for _, path in top}
        for rel, path in entries:
            try:
                file_meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise RefsError(f"{path}: {exc}") from exc
            role = _word(file_meta.get("role")) or None
            if role is not None and not (isinstance(role, str) and ROLE_PATTERN.match(role)):
                if skipped is not None:
                    skipped.append({"file": str(path), "reason": "role must be one lowercase word or hyphenated words"})
                role = None
            file_title = str(file_meta.get("title") or path.stem)
            files.append((rel, file_title, role))
            for figure in inline_figures(body):
                if is_decorative(figure["description"]) or "://" in figure["target"]:
                    continue
                image = Path(os.path.normpath(path.parent / unquote(figure["target"])))
                if (image.is_file() and image.is_relative_to(self.ref_dir(ref_id))
                        and image.stat().st_size >= MIN_FIGURE_BYTES):
                    figures.append((rel, {**figure, "label": image.stem},
                                    image.relative_to(self.ref_dir(ref_id)).as_posix(),
                                    file_meta.get("url") if isinstance(file_meta.get("url"), str) else None))
            content = _word(file_meta.get("content", "extracted"))
            based_on = _word(file_meta.get("based_on")) or None
            url = file_meta.get("url")
            found = split_markdown(_NOT_TEXT.sub("", body), file=rel)
            problem = None
            if content not in CONTENT_LABELS:
                problem = f"content must be one of {', '.join(CONTENT_LABELS)}"
            elif based_on is not None and based_on not in BASES:
                problem = f"based_on must be one of {', '.join(BASES)}"
            elif content == "described" and found and not based_on:
                problem = f"it has content but based_on is empty; set it to what it was written from ({', '.join(BASES)})"
            if problem:
                if skipped is not None:
                    skipped.append({"file": str(path), "reason": problem})
                continue
            document = " ".join(part for part in (file_title, role.replace("-", " ") if role else "") if part)
            corrected = transcribed_pages(file_meta)
            summarized = content == "extracted" and summary_in(body) is not None
            for section in found:
                fixed = content == "extracted" and _page_of(section.heading) in corrected
                if summarized and section.heading.split(" > ")[-1] == "Summary":
                    # Our writing above the source's code: described, from looking at the code.
                    sections.append((section, "described", "viewing", url if isinstance(url, str) else None,
                                     role, document))
                    continue
                sections.append((section, "transcribed" if fixed else content,
                                 "viewing" if fixed else (based_on if content == "described" else None),
                                 url if isinstance(url, str) else None, role, document))
            # Links to the reference's own files are kept too, from our writing and from the source's own pages
            # (a cross-reference the course makes, written as a link where it makes it), so a check finds broken ones.
            own = f"../{rel}" if path in top_paths else rel
            links += [(section.file, section.heading, target or ref_id, fragment, line)
                      for section in found for target, fragment, line in links_in(section.body, own)
                      if target != ref_id or fragment]

        details = {key: value for key, value in meta.items() if key not in RESERVED_FIELDS and not key.startswith("_")}
        renamed = renamed_media(self.ref_dir(ref_id))
        part_of = str(meta["part_of"]).strip() if meta.get("part_of") else None
        # Before the text, outside its order: a record of the reference itself, found even when it holds no text.
        catalogue = Section(file=CATALOGUE_FILE, heading=CATALOGUE_HEADING, body=_catalogue(meta, details))

        with self.db:
            self._drop_rows(ref_id)
            self.db.execute(
                "INSERT INTO refs (id, kind, title, author, url, added, link_only, library, dir, details, "
                "part_of) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ref_id, meta["kind"], str(meta["title"]), meta.get("author"), url_of(meta),
                 str(meta["added"]), int(bool(meta.get("link_only"))), self.library_of(ref_id),
                 str(self.ref_dir(ref_id)), json.dumps(details, default=str, ensure_ascii=False), part_of),
            )
            pairs = [pair for key, raw in details.items() for pair in _detail_pairs(key, raw)]
            if part_of:
                pairs.append(("part_of", part_of.casefold()))
            self.db.executemany("INSERT INTO ref_details (ref_id, key, value) VALUES (?, ?, ?)",
                                [(ref_id, key, value) for key, value in pairs])
            self.db.executemany("INSERT INTO files (ref_id, position, file, title, role) VALUES (?, ?, ?, ?, ?)",
                                [(ref_id, number, *entry) for number, entry in enumerate(files)])
            self.db.executemany("INSERT INTO ref_links (ref_id, file, heading, target, fragment, line, lead) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                [(ref_id, *entry, lead_word(entry[-1])) for entry in links])
            seen: dict[tuple[str, str], int] = {}
            entries = [(-1, (catalogue, "described", "description", None, None, "catalogue"))]
            entries += list(enumerate(sections))
            for position, (section, content, based_on, url, role, document) in entries:
                place = (section.file, section.heading)
                seen[place] = seen.get(place, 0) + 1
                attempt = 0
                key = _section_key(ref_id, *place, seen[place])
                while self.db.execute("SELECT 1 FROM sections WHERE key = ?", (key,)).fetchone():
                    attempt += 1  # two places hashing alike is vanishingly rare, but must not fail
                    key = _section_key(ref_id, *place, seen[place], attempt)
                cursor = self.db.execute(
                    "INSERT INTO sections (key, ref_id, position, file, content, based_on, url, role, weight) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (key, ref_id, position, section.file, content, based_on, url, role,
                     search_weight(section.file, section.body)),
                )
                self.db.execute(
                    "INSERT INTO sections_fts (rowid, heading, body, document) VALUES (?, ?, ?, ?)",
                    (cursor.lastrowid, section.heading, section.body, document),
                )
            # A picture shown in several places is one figure, placed where it lives: the file whose media folder
            # holds it (a deck's slide picture in that deck), not another that shows the same bytes.
            figures.sort(key=lambda entry: not entry[2].startswith(f"{MEDIA_DIR}/{entry[0].removesuffix('.md')}/"))
            for file, figure, image, url in figures:
                cursor = self.db.execute(
                    "INSERT OR IGNORE INTO figures (key, ref_id, file, label, image, described, url) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (_figure_key(ref_id, renamed.get(image, image)), ref_id, file, figure["label"], image, int(bool(figure["description"])), url),
                )
                if cursor.rowcount:
                    self.db.execute(
                        "INSERT INTO figures_fts (rowid, place, context, description) VALUES (?, ?, ?, ?)",
                        (cursor.lastrowid, figure["where"], figure["context"], figure["description"]),
                    )
        return len(sections)

    def _on_disk(self) -> list[str]:
        return sorted({folder.name for folder in _ref_folders(self.root)} | set(self._shared_dirs))

    def reindex(self) -> dict:
        """Rebuild the whole index from the folders on disk.

        A reference whose files cannot be read is reported under `failed` and keeps whatever
        index entries it had, so one bad hand edit never makes a reference silently disappear.
        Only references whose folder is gone are dropped.
        """
        on_disk = self._on_disk()
        indexed: dict[str, int] = {}
        failed: list[dict] = []
        skipped: list[dict] = []
        for ref_id in on_disk:
            try:
                indexed[ref_id] = self.index(ref_id, skipped)
            except RefsError as exc:
                # still_searchable: its entries from the last successful index are kept, and may be out of date.
                still = ID_PATTERN.match(ref_id) is not None and self.exists(ref_id)
                failed.append({"ref": ref_id, "reason": str(exc), "still_searchable": still})
        failed += self._misnamed()
        gone = [row["id"] for row in self.db.execute("SELECT id FROM refs") if row["id"] not in on_disk]
        with self.db:
            for ref_id in gone:
                self._drop_rows(ref_id)
        return {"indexed": indexed, "dropped": gone, "failed": failed, "skipped_files": skipped}

    def _misnamed(self) -> list[dict]:
        return [entry for root in (self.root, *(library.path for library in self.shared)) for entry in _misnamed(root)]

    def _unindexed(self) -> list[dict]:
        """References that are on disk but not in the index. Any that can be indexed now are, and drop off the list."""
        known = {row["id"] for row in self.db.execute("SELECT id FROM refs")}
        missing = [{"ref": entry["ref"], "reason": entry["reason"]} for entry in self._misnamed()]
        for ref_id in self._on_disk():
            if ref_id in known:
                continue
            try:
                self.index(ref_id)
            except RefsError as exc:
                missing.append({"ref": ref_id, "reason": str(exc)})
        return missing

    def _drop_rows(self, ref_id: str) -> None:
        self.db.execute(
            "DELETE FROM sections_fts WHERE rowid IN (SELECT id FROM sections WHERE ref_id = ?)", (ref_id,)
        )
        self.db.execute(
            "DELETE FROM figures_fts WHERE rowid IN (SELECT id FROM figures WHERE ref_id = ?)", (ref_id,)
        )
        self.db.execute("DELETE FROM refs WHERE id = ?", (ref_id,))

    def held_works(self, kind: str | None = None) -> dict[str, list[str]]:
        """The ids of the references that hold each work, by work_key; with `kind`, only those of that kind."""
        groups: dict[str, list[str]] = {}
        for row in self.db.execute("SELECT id, kind, url, details FROM refs ORDER BY id"):
            if kind is None or row["kind"] == kind:
                if key := work_key(row["kind"], row["url"], json.loads(row["details"] or "{}")):
                    groups.setdefault(key, []).append(row["id"])
        return groups

    def copies(self) -> dict[str, list[str]]:
        """For each reference that is a copy of a work another reference also holds, the ids of the other copies."""
        groups = self.held_works()
        return {ref_id: [other for other in ids if other != ref_id]
                for ids in groups.values() if len(ids) > 1 for ref_id in ids}

    def borrowed_works(self) -> list[dict]:
        """Links from a course to a work it does not hold: a paper or other source that is not part of it. A course
        holds the papers it uses, so that it can be shared or removed with them. A book is none of these: it stands by
        itself, and every course that uses it links the one."""
        rows = self.db.execute(
            "SELECT l.ref_id, l.target, l.file, l.line, w.part_of FROM ref_links l "
            "JOIN refs c ON c.id = l.ref_id JOIN refs w ON w.id = l.target "
            "WHERE c.kind = 'course' AND w.kind NOT IN ('course', 'book') AND l.target != l.ref_id "
            "AND COALESCE(w.part_of, '') != l.ref_id ORDER BY l.ref_id, l.rowid").fetchall()
        return [{"ref": row["ref_id"], "target": row["target"], "file": row["file"], "line": row["line"],
                 **({"held_by": row["part_of"]} if row["part_of"] else {})} for row in rows]

    def _ref(self, ref_id: str) -> dict:
        row = self.db.execute("SELECT * FROM refs WHERE id = ?", (ref_id,)).fetchone()
        if row is None and self.has_files(ref_id):
            # On disk but not in the index: copied in by hand, or unreadable the last time it was indexed.
            try:
                self.index(ref_id)
            except RefsError as exc:
                raise RefsError(
                    f"reference '{ref_id}' is in the library folder but cannot be indexed: {exc}. "
                    f"Fix that file, then run `course refs reindex`."
                ) from exc
            row = self.db.execute("SELECT * FROM refs WHERE id = ?", (ref_id,)).fetchone()
        if row is None:
            raise RefsError(f"no reference with id '{ref_id}'; `course refs list` shows what is in the library")
        ref = {"ref": row["id"], "kind": row["kind"], "title": row["title"], "author": row["author"],
               "url": row["url"], "added": row["added"], "library": row["library"],
               "path": str(self.ref_dir(row["id"]))}
        if row["part_of"]:
            ref["part_of"] = row["part_of"]
        if details := json.loads(row["details"] or "{}"):
            ref["details"] = details
        if row["link_only"]:
            ref["link_only"] = True
        return ref

    # ---- details and roles: written to the files, then reindexed ---------------------

    def set_details(self, ref_id: str, changes: dict[str, object]) -> dict:
        """Set or clear (with None) details in a reference's context.md, such as a course's institution or level,
        or its author, which a source's own metadata can get wrong."""
        folder = self.writable(ref_id)
        self._ref(ref_id)
        for key, value in changes.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]*", key):
                raise RefsError(f"'{key}' is not a usable field name; use lowercase letters, digits and underscores")
            if key in RESERVED_FIELDS - {"part_of", "author"}:
                raise RefsError(f"'{key}' is set by the tool or by its own option, not as a detail")
            if key == "author" and value is not None and not isinstance(value, str):
                raise RefsError("author is one line of text; give several names with commas between them")
            if isinstance(value, dict) and any(isinstance(sub, dict) for sub in value.values()):
                raise RefsError(f"{key}: a detail is a value, a list of values, or a mapping of words to those")
            if key == "part_of" and value is not None:
                if str(value) == ref_id or not self.has_files(str(value)):
                    raise RefsError(f"part_of must name another reference in the library; '{value}' is not one")
                if self._ref(ref_id)["kind"] == "book":
                    raise RefsError("a book stands by itself, so every course that uses it can share it: it is part of none")
        path = folder / CONTEXT_FILE
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
        for key, value in changes.items():
            if value is None:
                meta.pop(key, None)
            else:
                meta[key] = typed_detail(key, value)
        path.write_text(frontmatter.join(meta, body), encoding="utf-8", newline="\n")
        write_index(folder)
        self.index(ref_id)
        return self._ref(ref_id)

    def fix_page(self, ref_id: str, file: str, page: int, markdown: str, *, reindex: bool = True,
                 moments: Moments | None = None) -> dict:
        """Replace one page of a paged text file with a reader's transcription of it, kept when the file is re-added.

        With `reindex` False the page is written but the search index is left for the caller to rebuild, as
        fix_pages does once for many pages; `moments` is the reference's video_moments, when the caller has them."""
        folder = self.writable(ref_id)
        rel = file.removeprefix(f"{TEXT_DIR}/")
        path = folder / TEXT_DIR / rel
        if path.suffix != ".md" or not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
            raise RefsError(f"'{file}' is not a text file of '{ref_id}'; its files are: {', '.join(sorted(self.text_files(ref_id)))}")
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
        if meta.get("content") != "extracted":
            raise RefsError(f"'{rel}' is not the source's own text; change our own writing with the command that wrote it")
        blocks = page_blocks(body)
        if page not in blocks:
            raise RefsError(f"'{rel}' has no page {page}; it has pages {min(blocks, default=0)} to {max(blocks, default=0)}")
        text = markdown.strip()
        if not text:
            raise RefsError("the transcription is empty")
        if _PAGE_HEADING.search(text):
            raise RefsError("give the page's text only, without its \"## Page N\" heading")
        tail = "\n\n" if blocks[page].endswith("\n\n") else "\n"
        pointer = re.search(rf"^.*{BUILD_POINTER}.*$", blocks[page], re.MULTILINE)
        if pointer:
            # An earlier build of a slide: the transcription is what this step shows or adds. The pointer, which
            # keeps the page out of search and says which step it is, is the tool's and stays.
            line = re.sub(r"\s*_(What it (shows|adds)|It adds no text)[^\n]*$", "", pointer.group(0))
            what = "What it shows" if re.search(r"\(build 1 of \d+\)", line) else "What it adds"
            head = blocks[page][:pointer.start()] + f"{line} _{what}:_"
            body = body.replace(blocks[page], f"{head}\n\n{text}{tail}", 1)
            return self._save_page(ref_id, path, rel, meta, body, page, build_step=True, reindex=reindex,
                                   moments=moments)
        # The page's pictures, and the note on how its slide was built up, are the tool's and stay.
        have = _targets(text)
        keep = [line for line in _picture_lines(blocks[page]) if (_PICTURE.match(line).group(2) or
                                                                   _PICTURE.match(line).group(3)) not in have]
        keep += re.findall(r"_Built up over pages [^\n]*_", blocks[page])
        text = carry_descriptions("\n\n".join([text, *keep]), blocks[page])
        footer = _FOOTER_NOTE.search(blocks[page])
        note = f"{footer.group(0)}\n\n" if footer and not _FOOTER_NOTE.search(text) else ""
        body = body.replace(blocks[page], f"## Page {page}\n\n{note}{text}{tail}", 1)
        return self._save_page(ref_id, path, rel, meta, body, page, reindex=reindex, moments=moments)

    def _save_page(self, ref_id: str, path: Path, rel: str, meta: dict, body: str, page: int,
                   build_step: bool = False, reindex: bool = True, moments: Moments | None = None) -> dict:
        """Write a transcribed page, with the links someone put around its words put back."""
        _set_transcribed(meta, transcribed_pages(meta) | {page})
        added = [entry for entry in meta.get(ADDED_LINKS) or [] if isinstance(entry, dict)]
        here = [entry for entry in added if entry.get("page") == page]
        lost: list[dict] = []
        if here:
            body, kept, lost = apply_links(body, here, rel)
            meta[ADDED_LINKS] = [entry for entry in added if entry.get("page") != page] + kept
            if not meta[ADDED_LINKS]:
                meta.pop(ADDED_LINKS)
        if rel.endswith(".pdf.md"):
            if moments is None:
                moments = self.video_moments(ref_id)
            body = deck_contents(mark_unchecked(body, transcribed_pages(meta)),
                                 moments.get(rel))  # its slide list follows the new title
        path.write_text(frontmatter.join(meta, body), encoding="utf-8", newline="\n")
        if reindex:
            self.index(ref_id)
        result = {"ref": ref_id, "file": rel, "page": page, TRANSCRIBED: meta[TRANSCRIBED], "content": "transcribed",
                  **({"build_step": True} if build_step else {})}
        if here:
            result["links_kept"] = len(here) - len(lost)
        if lost:
            # The new transcription does not have these words once: the link is gone; add it again with link-text.
            result["links_lost"] = lost
        return result

    def fix_pages(self, ref_id: str, entries: list) -> dict:
        """Apply many pages' transcriptions, each {"file", "page", "path"} with `path` a markdown file to read,
        in the order given, and rebuild the search index once at the end. A page that cannot be applied is
        listed under `failed` with its error, and the others still are."""
        self.writable(ref_id)  # a reference that cannot be changed here fails the whole call
        moments = self.video_moments(ref_id)
        applied, links_kept = 0, 0
        failed: list[dict] = []
        lost: list[dict] = []
        for number, entry in enumerate(entries):
            where = entry if isinstance(entry, dict) else {}
            file, page, source = where.get("file"), where.get("page"), where.get("path")
            try:
                if not isinstance(entry, dict):
                    raise RefsError(f"entry {number} is not an object with \"file\", \"page\" and \"path\"")
                if not isinstance(file, str) or not file:
                    raise RefsError("\"file\" must name a text file of the reference")
                if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                    raise RefsError("\"page\" must be a page number from 1")
                if not isinstance(source, str) or not source:
                    raise RefsError("\"path\" must name the markdown file holding the page's transcription")
                try:
                    markdown = Path(source).read_text(encoding="utf-8", errors="replace")
                except OSError as exc:
                    raise RefsError(f"cannot read '{source}': {exc}") from exc
                result = self.fix_page(ref_id, file, page, markdown, reindex=False, moments=moments)
            except RefsError as exc:
                failed.append({"file": file, "page": page, "error": str(exc)})
                continue
            applied += 1
            links_kept += result.get("links_kept", 0)
            lost += [{"file": result["file"], "page": page, **item} for item in result.get("links_lost", [])]
        if applied:
            self.index(ref_id)
        return {"ref": ref_id, "applied": applied, "failed": failed, "links_kept": links_kept, "links_lost": lost}

    def summarize(self, ref_id: str, file: str, summary: str | None) -> dict:
        """Write a summary of a code file (or another file not in pages) above its code, kept when it is added again;
        with `summary` None, take it away. A file not taken from the source, or one in pages, is refused: its own
        text or its pages say what it is."""
        path, rel = self._source_file(ref_id, file)
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
        if summary is None:
            had = summary_in(body) is not None
            path.write_text(frontmatter.join(meta, with_summary(body, None)), encoding="utf-8", newline="\n")
            if meta.get("role") == VIDEO_ROLE:
                self.refresh_decks(ref_id)
            return {"ref": ref_id, "file": rel, "removed": had, "sections": self.index(ref_id)}
        if meta.get("content") != "extracted":
            raise RefsError(f"'{file}' is not text taken from the source; a summary is for the source's code files, "
                            f"an outline for a lecture video's transcript")
        if re.search(r"^## Page \d+\s*$", body, re.MULTILINE):
            raise RefsError(f"'{file}' is in pages: a summary is for a code file; its pages speak for themselves")
        text = summary.strip()
        if not text:
            raise RefsError("the summary is empty")
        if re.search(r"^#", text, re.MULTILINE):
            raise RefsError("a summary is plain paragraphs or a list, with no headings of its own")
        path.write_text(frontmatter.join(meta, with_summary(body, text)), encoding="utf-8", newline="\n")
        decks = self.refresh_decks(ref_id) if meta.get("role") == VIDEO_ROLE else []  # its outline shows in the decks
        return {"ref": ref_id, "file": rel, "words": len(text.split()), **({"decks": decks} if decks else {}),
                "sections": self.index(ref_id)}

    def convert_figures(self, ref_id: str, dry_run: bool = False) -> dict:
        """Make a reference's pictures PNG or JPG in place (convert_media), keep one copy of each and none oversized
        (slim_media), then index it again. With `dry_run`, only say what slimming would do and save."""
        folder = self.ref_dir(ref_id) if dry_run else self.writable(ref_id)
        if dry_run:
            return {"ref": ref_id, **slim_media(folder, dry_run=True)}
        result = convert_media(folder)
        result.update(slim_media(folder))
        self.index(ref_id)
        return {"ref": ref_id, **result}

    def _source_file(self, ref_id: str, file: str) -> tuple[Path, str]:
        """A text file of a reference, and its name under text/."""
        folder = self.writable(ref_id)
        rel = file.removeprefix(f"{TEXT_DIR}/")
        path = folder / TEXT_DIR / rel
        if path.suffix != ".md" or not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
            raise RefsError(f"'{file}' is not a text file of '{ref_id}'; its files are: {', '.join(sorted(self.text_files(ref_id)))}")
        return path, rel

    def link_words(self, ref_id: str, file: str, words: str, to: str, page: int | None = None,
                   within: str | None = None, remove: bool = False) -> dict:
        """Put a link to `to` around words a page of the source already has, where the course points at another of
        its parts; or, with `remove`, take one away. Kept when the page is transcribed again or the file added again."""
        path, rel = self._source_file(ref_id, file)
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
        if meta.get("content") != "extracted":
            raise RefsError(f"'{rel}' is not the source's own text; write links into our own writing with the "
                            f"command that wrote it")
        words = " ".join(words.split())
        if not words or "[" in words or "]" in words:
            raise RefsError("give the words to link as the page has them, without [ or ]")
        to = to.strip()
        self._ref(ref_id)
        if to.startswith("ref:"):
            target, _, fragment = to[4:].partition("#")
            landing = self.resolve(target, unquote(fragment))
            written = to
        else:
            target_file, _, section = to.removeprefix(f"{TEXT_DIR}/").partition("#")
            if target_file not in self.text_files(ref_id):
                raise RefsError(f"'{target_file}' is not a text file of '{ref_id}'; name one as `course refs show` "
                                f"does, or another reference as ref:<id>#<file>")
            to = target_file + (f"#{section}" if section else "")
            landing = self.resolve(ref_id, target_file + (f"/{section}" if section else ""))
            written = link_from(rel, to)
        if "problem" in landing:
            raise RefsError(f"the link would land nowhere: {landing['problem']}")
        blocks = page_blocks(body)
        if blocks and page is None:
            raise RefsError(f"'{rel}' is in pages; say which with --page")
        if page is not None and page not in blocks:
            raise RefsError(f"'{rel}' has no page {page}" + (
                f"; it has pages {min(blocks)} to {max(blocks)}" if blocks else "; it is not in pages, so leave --page out"))
        entry = {**({"page": page} if page is not None else {}), "words": words, "to": to,
                 **({"within": " ".join(within.split())} if within else {})}
        added = [item for item in meta.get(ADDED_LINKS) or [] if isinstance(item, dict)]
        same = [item for item in added if item.get("page") == page and item.get("words") == words and item.get("to") == to]
        region = blocks[page] if page is not None else body
        if remove:
            if not same:
                raise RefsError(f"no link to {to} around \"{words}\" was added there")
            linked = re.compile(rf"\[({_words_pattern(words)})\]\(\s*{re.escape(written)}\s*\)")
            changed = linked.sub(lambda match: match.group(1), region, count=1)
            added = [item for item in added if item not in same]
        else:
            changed, problem = place_link(region, words, written, entry.get("within"))
            if problem:
                raise RefsError(f"cannot link the words: {problem}")
            added = [item for item in added if item not in same] + [entry]
        body = body.replace(region, changed, 1) if page is not None else changed
        if added:
            meta[ADDED_LINKS] = added
        else:
            meta.pop(ADDED_LINKS, None)
        path.write_text(frontmatter.join(meta, body), encoding="utf-8", newline="\n")
        self.index(ref_id)
        return {"ref": ref_id, "file": rel, **({"page": page} if page is not None else {}), "words": words,
                "to": landing, **({"removed": True} if remove else {"link": f"[{words}]({written})"})}

    def _held_urls(self, ref_id: str) -> dict[str, list[tuple[str | None, str]]]:
        """Web addresses the library holds the content of, by url_key: (the reference, None for this one; its
        text file, '' for a reference held as a whole, such as a video kept as a link)."""
        held: dict[str, list] = {}
        text_dir = self.ref_dir(ref_id) / TEXT_DIR
        for path in sorted(text_dir.rglob("*.md")) if text_dir.is_dir() else []:
            try:
                meta = frontmatter.split(path.read_text(encoding="utf-8"))[0]
            except ValueError:
                continue
            if meta.get("content", "extracted") != "described" and isinstance(meta.get("url"), str):
                if key := url_key(meta["url"]):
                    held.setdefault(key, []).append((None, path.relative_to(text_dir).as_posix()))
                    # A file of a whole GitHub repository, kept under its branch's name, has a page of its own there.
                    inside = re.search(r"(?:^|/)raw/(.+/.+)$", str(meta.get("original") or ""))
                    if inside and re.fullmatch(r"github\.com/[^/]+/[^/]+", key):
                        held.setdefault(f"{key}/blob/" + inside.group(1), []).append(
                            (None, path.relative_to(text_dir).as_posix()))
        others: dict[str, list] = {}
        for row in self.db.execute("SELECT DISTINCT ref_id, file, url FROM sections WHERE url IS NOT NULL "
                                   "AND content != 'described' AND ref_id != ? AND position >= 0", (ref_id,)):
            if key := url_key(row["url"]):
                others.setdefault(key, []).append((row["ref_id"], row["file"]))
        for row in self.db.execute("SELECT id, url FROM refs WHERE id != ?", (ref_id,)):
            if row["url"] and (key := url_key(row["url"])) and key not in others:
                others[key] = [(row["id"], "")]
        for key, places in others.items():
            held.setdefault(key, places)  # this reference's own copy comes first
        return held

    def _headings(self, ref_id: str, other: str | None, file: str) -> set[str]:
        """The section names (as heading_slug writes them) of a file of this reference, or of `other`."""
        if other is None:
            try:
                body = frontmatter.split((self.ref_dir(ref_id) / TEXT_DIR / file).read_text(encoding="utf-8"))[1]
            except (OSError, ValueError):
                return set()
            return {heading_slug(match.group(2)) for match in _HEADING.finditer(body)}
        return {heading_slug(row[0]) for row in self.db.execute(
            "SELECT f.heading FROM sections s JOIN sections_fts f ON f.rowid = s.id WHERE s.ref_id = ? AND s.file = ?",
            (other, file))}

    def point_links_home(self, ref_id: str) -> int:
        """Point the links in a reference's source pages at the library's copy of what they link to.

        A link to a web address whose content this reference holds as a text file (matched by the address the file
        came from) becomes a link to that file; one another reference holds becomes a ref: link. They are the page's
        own links, so nothing of ours is added; addresses the library does not hold stay as they are. Returns how
        many links changed.
        """
        folder = self.writable(ref_id)
        text_dir = folder / TEXT_DIR
        held = self._held_urls(ref_id)
        changed = 0
        for path in sorted(text_dir.rglob("*.md")) if text_dir.is_dir() else []:
            try:
                meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if meta.get("type") != "reference-text" or meta.get("content", "extracted") == "described":
                continue
            rel = path.relative_to(text_dir).as_posix()
            count = 0

            def home(match: re.Match) -> str:
                nonlocal count
                url = match.group(2) or match.group(3)
                places = list(dict.fromkeys(held.get(url_key(url) or "", [])))
                if len(places) > 1:  # a zip's files: its README speaks for them, if they share a folder that has one
                    tops = {file.partition("/")[0] for other, file in places if other is None}
                    places = [place for place in places if len(tops) == 1 and place == (None, f"{min(tops)}/README.md")]
                if len(places) != 1:
                    return match.group(0)  # not held, or held as several files with no README: the address stays
                other, file = places[0]
                fragment = unquote(url.partition("#")[2])
                slug = fragment if file and fragment and fragment in self._headings(ref_id, other, file) else ""
                if other is None:
                    written = link_from(rel, file + (f"#{slug}" if slug else ""))
                else:
                    inside = "/".join(part for part in (file, slug) if part)
                    written = f"ref:{other}" + (f"#{quote(inside)}" if inside else "")
                count += 1
                return f"[{match.group(1)}]({written}{match.group(4) or ''})"

            new = _URL_LINK.sub(home, body)
            if count:
                path.write_text(frontmatter.join(meta, new), encoding="utf-8", newline="\n")
                changed += count
        return changed

    def set_role(self, ref_id: str, role: str | None, files: list[str]) -> dict:
        """Label text files of a reference with the part they play, such as syllabus or assignment."""
        folder = self.writable(ref_id)
        if role is not None:
            role = role.strip().lower()
            if not ROLE_PATTERN.match(role):
                raise RefsError(f"'{role}' is not a usable role; use lowercase words joined by hyphens, like problem-set")
        paths = []
        for file in files:
            rel = file.removeprefix(f"{TEXT_DIR}/")
            path = folder / TEXT_DIR / rel
            if path.suffix != ".md" or not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
                known = sorted(self.text_files(ref_id))
                raise RefsError(f"'{file}' is not a text file of '{ref_id}'; its files are: {', '.join(known)}")
            paths.append(path)
        for path in paths:
            meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
            if role is None:
                meta.pop("role", None)
            else:
                meta["role"] = role
            path.write_text(frontmatter.join(meta, body), encoding="utf-8", newline="\n")
        self.index(ref_id)
        return {"ref": ref_id, "role": role, "files": self.show(ref_id)["files"]}

    def organize(self, ref_id: str, data: object) -> dict:
        """Put a reference's text files in units, in order, with when each part happens and each graded file's
        assessment, as `outline` gives it back. The whole outline is checked first: with any problem nothing is
        written. A file given an `assessment` has it set (null clears it); a file given none keeps whatever it has.
        """
        folder = self.writable(ref_id)
        text_dir = folder / TEXT_DIR
        files: dict[str, set[int]] = {}
        for path in sorted(text_dir.rglob("*.md")) if text_dir.is_dir() else []:
            try:
                body = frontmatter.split(path.read_text(encoding="utf-8"))[1]
            except ValueError:
                body = ""
            files[path.relative_to(text_dir).as_posix()] = set(page_blocks(body))
        units, assessments, problems = check_outline(data, files)
        if problems:
            raise RefsError("the outline was not written; fix these and give it again:\n- " + "\n- ".join(problems))
        for rel, graded in assessments.items():
            path = text_dir / rel
            meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
            if graded:
                meta[ASSESSMENT] = graded
            else:
                meta.pop(ASSESSMENT, None)
            path.write_text(frontmatter.join(meta, body), encoding="utf-8", newline="\n")
        write_index(folder, units=units)
        self.index(ref_id)
        found = stored_outline(folder) or ([], [])
        kinds = assessment.declared_kinds(self._read_meta(ref_id))
        warnings = [f"{TEXT_DIR}/{rel}: assessment: {problem}" for rel, graded in assessments.items()
                    for problem in assessment.problems(graded, kinds, files)]
        return {"ref": ref_id, "units": [{"title": unit.title, "files": len({entry.file for entry in walk(unit.entries)})}
                                         for unit in found[0]], "unplaced": found[1],
                **({"warnings": warnings} if warnings else {})}

    def outline(self, ref_id: str) -> dict:
        """A reference's units as `organize` takes them, and the files in none."""
        folder = self.ref_dir(ref_id)
        meta = self._read_meta(ref_id)
        found = stored_outline(folder)
        if found is None:
            return {"ref": ref_id, "outline": {"units": []}, "unplaced": meta["_order"],
                    "note": "its files are not in units yet; `course refs organize` puts them in units"}

        return {"ref": ref_id, "outline": as_data(found[0], lambda rel: self._assessment(folder, rel),
                                                  as_date(meta.get(STARTS))), "unplaced": found[1]}

    def _assessment(self, folder: Path, rel: str) -> dict | None:
        try:
            value = frontmatter.split((folder / TEXT_DIR / rel).read_text(encoding="utf-8"))[0].get(ASSESSMENT)
        except (OSError, ValueError):
            return None
        return value if isinstance(value, dict) and value else None

    def topics(self, topic: str | None = None, kind: str | None = "course", ref_id: str | None = None,
               where: dict[str, str] | None = None) -> dict:
        """The topics the outlines of the references in scope name, or, for one topic, where each teaches it.

        Without `topic`: every topic in use (matched ignoring case, shown as first written), with the references
        that carry it and how many places (units, items, parts) are tagged with it. With `topic`: for each reference
        in scope, the units that teach it, each with the files it applies to (when, and week where `week_of` gives
        one) and the unit's graded files with their assessment; or why it has none, so absence shows.
        """
        if ref_id is not None:
            self._ref(ref_id)
        clause, params = _where_sql(where)
        rows = self.db.execute(
            f"SELECT r.id, r.title FROM refs r WHERE (:kind IS NULL OR r.kind = :kind) "
            f"AND (:ref IS NULL OR r.id = :ref) {clause} ORDER BY r.id",
            {"kind": kind, "ref": ref_id, **params}).fetchall()
        outlines = {}
        for row in rows:
            found = stored_outline(self.ref_dir(row["id"]))
            outlines[row["id"]] = None if found is None else found[0]
        not_organized = [ref for ref, units in outlines.items() if units is None]
        if topic is None:
            vocabulary: dict[str, dict] = {}
            for ref, units in outlines.items():
                for _unit, _entry, names in tagged(units or []):
                    for name in names:
                        word = vocabulary.setdefault(topic_key(name), {"topic": name, "count": 0, "refs": []})
                        word["count"] += 1
                        if ref not in word["refs"]:
                            word["refs"].append(ref)
            carrying = {ref for word in vocabulary.values() for ref in word["refs"]}
            return {"refs": len(outlines),
                    "topics": [vocabulary[key] for key in sorted(vocabulary)],
                    "without_topics": [ref for ref, units in outlines.items() if units is not None and ref not in carrying],
                    **({"not_organized": not_organized} if not_organized else {})}
        if not topic_key(topic):
            raise RefsError("give the topic as some words")
        result = []
        for row in rows:
            ref, units = row["id"], outlines[row["id"]]
            entry_of = {"ref": ref, "title": row["title"]}
            if units is None:
                result.append({**entry_of, "missing": "not organized into units"})
                continue
            if not any(True for _ in tagged(units)):
                result.append({**entry_of, "missing": "its outline names no topics"})
                continue
            found = teaching(units, topic)
            if not found:
                result.append({**entry_of, "missing": "its outline does not name this topic"})
                continue
            folder = self.ref_dir(ref)
            starts = as_date((self._ref(ref).get("details") or {}).get(STARTS))
            text_dir = folder / TEXT_DIR
            title = {}

            def shown(rel: str) -> str:
                if rel not in title:
                    title[rel] = _file_title(text_dir, rel)
                return title[rel]

            places = []
            for unit, whole, entries in found:
                files = []
                for entry in entries:
                    week = week_of(entry.when, starts)
                    files.append({"file": f"{TEXT_DIR}/{entry.file}", "title": entry.title or shown(entry.file),
                                  **({"page": entry.page} if entry.page is not None else {}),
                                  **({"when": entry.when} if entry.when else {}),
                                  **({WEEK: week} if week is not None else {})})
                graded = []
                for rel in dict.fromkeys(entry.file for entry in walk(unit.entries) if entry.page is None):
                    assessment = self._assessment(folder, rel)
                    if assessment:
                        graded.append({"file": f"{TEXT_DIR}/{rel}", "title": shown(rel),
                                       ASSESSMENT: with_weeks(assessment, starts)})
                places.append({"unit": unit.title, "on": "unit" if whole else "items", "files": files,
                               **({"graded": graded} if graded else {})})
            result.append({**entry_of, "path": str(folder), "units": places})
        return {"topic": topic, "refs": result}

    # ---- commands -------------------------------------------------------------------

    def remove(self, ref_id: str) -> dict:
        if not self.has_files(ref_id):
            self._ref(ref_id)  # raises a clear error when it is unknown to the index too
        folder = self.writable(ref_id)
        with self.db:
            self._drop_rows(ref_id)
        shutil.rmtree(folder, ignore_errors=True)
        result = {"removed": ref_id}
        if ref_id in self._shared_dirs:
            # Removing an own copy uncovers the shared reference it was hiding.
            self.index(ref_id)
            result["now_from"] = self._shared_dirs[ref_id][0]
        return result

    def list(self, kind: str | None = None, where: dict[str, str] | None = None, uses: str | None = None,
             uses_as: str | None = None) -> dict:
        not_indexed = self._unindexed()
        clause, params = _where_sql(where, uses, uses_as)
        rows = self.db.execute(
            f"""
            SELECT r.id, COUNT(s.id) AS sections
            FROM refs r LEFT JOIN sections s ON s.ref_id = r.id AND s.position >= 0
            WHERE (:kind IS NULL OR r.kind = :kind) {clause}
            GROUP BY r.id ORDER BY r.kind, r.title
            """,
            {"kind": kind, **params},
        ).fetchall()
        references = []
        copies = self.copies()
        for row in rows:
            ref = {**self._ref(row["id"]), "sections": row["sections"]}
            if row["id"] in copies:
                ref["copies"] = copies[row["id"]]  # the same work, held by another course
            if ref["library"] == OWN and row["id"] in self._shared_dirs:
                ref["hides"] = self._shared_dirs[row["id"]][0]  # an own copy of a shared reference
            references.append(ref)
        result = {"libraries": self.libraries(), "references": references}
        if not_indexed:
            result["not_indexed"] = not_indexed  # in the library folder, but invisible to search until fixed
        return result

    def libraries(self) -> list[dict]:
        """The own library and every shared one, with where each is."""
        found = [{"library": OWN, "path": str(self.root), "writable": True}]
        found += [{"library": library.name, "title": library.title, "path": str(library.path), "writable": False}
                  for library in self.shared]
        found += [{**problem, "unreadable": True} for problem in self.unreadable_shared]
        return found

    def _view(self, ref_id: str, file: str, place: str) -> dict | None:
        """Where to look at the original page or slide that some text or a figure came from.

        Text says what a page says; only the page itself shows how it looks. A PDF is kept in
        raw/ and can be opened at a page; `image` is that page as a picture, where it has been made. A slide deck or Word file can be looked at when a PDF
        of it, with the same name, was added beside it: slide N is then page N.
        """
        source = file.removesuffix(".md").removesuffix(".figures")
        raw = self.ref_dir(ref_id) / RAW_DIR
        number = _PLACE.match(place)
        if source.lower().endswith(".pdf"):
            original = raw / source
            if not original.is_file():  # its text was renamed since: the file itself says what it came from
                original = self._original_pdf(ref_id, file) or original
            page = int(number.group(2)) if number and number.group(1) == "Page" else None
        else:
            original = raw / (source.rsplit(".", 1)[0] + ".pdf")
            page = None
            if number and number.group(1) == "Slide" and original.is_file():
                page = self._slide_page(original, self.ref_dir(ref_id) / TEXT_DIR / f"{source}.md", int(number.group(2)))
        if not original.is_file():
            return None
        image = page_image(self.ref_dir(ref_id), original.relative_to(raw).as_posix(), page) if page else None
        return {"file": str(original), **({"page": page} if page else {}), **({"image": str(image)} if image else {})}

    def _original_pdf(self, ref_id: str, file: str) -> Path | None:
        """The PDF under raw/ that a text file's metadata names as its original."""
        text, raw = self._text_path(ref_id, file), self.ref_dir(ref_id) / RAW_DIR
        try:
            original = original_of(frontmatter.split(text.read_text(encoding="utf-8"))[0])
        except (OSError, ValueError):
            return None
        if not original or not original.lower().endswith(".pdf"):
            return None
        path = Path(os.path.normpath(text.parent / unquote(original)))
        return path if path.is_relative_to(raw) else None

    def _slide_page(self, pdf: Path, text: Path, slide: int) -> int | None:
        """The page of a deck's PDF that shows a slide, or None when that cannot be told.

        A PDF of a deck has a page per slide, except that most exports leave hidden slides
        out. Which was done is read off the page count; if it fits neither, no page is given
        rather than a wrong one.
        """
        if pdf not in self._page_counts:
            try:
                from pypdf import PdfReader

                self._page_counts[pdf] = len(PdfReader(str(pdf)).pages)
            except Exception:  # an unreadable PDF simply has no pages to point at
                self._page_counts[pdf] = 0
        pages = self._page_counts[pdf]
        try:
            meta, _ = frontmatter.split(text.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        total = meta.get("slides")
        hidden = [number for number in meta.get("hidden_slides") or [] if isinstance(number, int)]
        if not isinstance(total, int):
            return slide if slide <= pages else None  # added before slide counts were recorded
        if pages == total:
            return slide
        if pages == total - len(hidden):
            return None if slide in hidden else slide - sum(1 for number in hidden if number < slide)
        return None

    def show(self, ref_id: str) -> dict:
        ref = self._ref(ref_id)
        rows = self.db.execute(
            """
            SELECT s.key, s.file, s.content, s.role, f.heading, length(f.body) AS chars
            FROM sections s JOIN sections_fts f ON f.rowid = s.id
            WHERE s.ref_id = ? AND s.position >= 0 ORDER BY s.position
            """,
            (ref_id,),
        ).fetchall()
        outline = [
            {"section": row["key"], "locator": locator(row["file"], row["heading"]), "content": row["content"],
             **({"role": row["role"]} if row["role"] else {}), "chars": row["chars"]}
            for row in rows
        ]
        figures = self.db.execute(
            "SELECT COUNT(*), COALESCE(SUM(described), 0) FROM figures WHERE ref_id = ?", (ref_id,)
        ).fetchone()
        files = [{"file": row["file"], "title": row["title"], **({"role": row["role"]} if row["role"] else {})}
                 for row in self.db.execute("SELECT file, title, role FROM files WHERE ref_id = ? ORDER BY position",
                                            (ref_id,))]
        parts = [row["id"] for row in self.db.execute("SELECT id FROM refs WHERE part_of = ? ORDER BY title", (ref_id,))]
        uses = self._linked("SELECT l.target AS other, l.file, l.heading, l.line, r.title FROM ref_links l "
                            "LEFT JOIN refs r ON r.id = l.target WHERE l.ref_id = ? AND l.target != l.ref_id ORDER BY l.rowid", ref_id)
        used_by = self._linked("SELECT l.ref_id AS other, l.file, l.heading, l.line, r.title FROM ref_links l "
                               "JOIN refs r ON r.id = l.ref_id WHERE l.target = ? AND l.ref_id != l.target ORDER BY r.title, l.rowid", ref_id)
        found = stored_outline(self.ref_dir(ref_id))
        units = {} if found is None else {
            "units": [{"title": unit.title, "files": len({entry.file for entry in walk(unit.entries)})}
                      for unit in found[0]], "unplaced": found[1]}
        return {**ref, **units, **({"parts": parts} if parts else {}), **({"uses": uses} if uses else {}),
                **({"used_by": used_by} if used_by else {}), **({"context": CONTEXT_FILE} if any(f["file"] == CONTEXT_FILE for f in files) else {}),
                # Whether it has its teaching style: a course should, once it is collected.
                "style": STYLE_FILE if any(f["file"] == STYLE_FILE for f in files) else None,
                "files": [f for f in files if f["file"] not in TOP_FILES], "sections": outline,
                "figures": figures[0], "figures_described": figures[1]}

    def _linked(self, query: str, ref_id: str) -> list[dict]:
        """Links between references, one entry per other reference, each with the lines that link."""
        found: dict[str, dict] = {}
        for row in self.db.execute(query, (ref_id,)):
            entry = found.setdefault(row["other"], {"ref": row["other"], "title": row["title"],
                                                    "in_library": row["title"] is not None, "where": []})
            entry["where"].append({"locator": locator(row["file"], row["heading"]), "line": row["line"]})
        return list(found.values())

    def resolve(self, target: str, fragment: str = "") -> dict:
        """Where a link lands: the reference, and the file and section its fragment names, or why it lands nowhere.

        A fragment is a file as `course refs show` names it, optionally followed by `/` and a section's heading
        as `heading_slug` writes it (`slides.pdf.md/page-42`), or a section's id from a search.
        """
        landing: dict = {"ref": target}
        if self.db.execute("SELECT 1 FROM refs WHERE id = ?", (target,)).fetchone() is None:
            return {**landing, "in_library": False}
        if not fragment:
            return landing
        sections = ("SELECT s.key, s.file, f.heading FROM sections s JOIN sections_fts f ON f.rowid = s.id "
                    "WHERE s.ref_id = ? AND s.position >= 0")
        if re.fullmatch(r"[0-9a-f]{10}", fragment):
            row = self.db.execute(sections + " AND s.key = ?", (target, fragment)).fetchone()
            if row is not None:
                return {**landing, "file": row["file"], "section": row["key"], "heading": row["heading"]}
        files = [row["file"] for row in self.db.execute("SELECT file FROM files WHERE ref_id = ?", (target,))]
        file = max((name for name in files if fragment == name or fragment.startswith(name + "/")), key=len, default=None)
        if file is None:
            return {**landing, "problem": f"{target} has no file '{fragment}'; `course refs show {target}` lists them"}
        landing["file"] = file
        wanted = fragment[len(file) + 1:].casefold()
        if not wanted:
            return landing
        rows = self.db.execute(sections + " AND s.file = ? ORDER BY s.position", (target, file)).fetchall()
        # A heading with no text of its own, only headings under it, is no section: the first one under it is meant.
        under = (row for row in rows if wanted in map(heading_slug, row["heading"].split(" > ")[:-1]))
        for row in [row for row in rows if heading_slug(row["heading"]) == wanted] or [*under][:1]:
            found = {**landing, "section": row["key"], "heading": row["heading"]}
            body = self.db.execute("SELECT f.body FROM sections s JOIN sections_fts f ON f.rowid = s.id "
                                   "WHERE s.key = ?", (row["key"],)).fetchone()
            built = _POINTS_AT.search(body[0]) if body else None
            if built:  # it lands on an earlier build: the slide itself is on the page named
                found["note"] = f"an earlier build; the slide is completed on page {built.group(1)}"
            return found
        return {**landing, "problem": f"{target} › {file} has no section '{wanted}'; name one by its heading's "
                                      f"last part, lowercase, with hyphens (\"Page 42\" is page-42)"}

    def rename_file(self, ref_id: str, file: str, name: str, title: str | None = None) -> dict:
        """Give a text file of a reference a new name in its folder (and a new title), and point every link to it at
        the new name: in the reference's own files, in the units of its index.md, in the links put on its pages, and
        in `ref:` links from the other references of this library."""
        path, rel = self._source_file(ref_id, file)
        folder = self.writable(ref_id)
        if name != posixpath.basename(rel) and ("/" in name or not re.fullmatch(r"[a-z0-9][a-z0-9._-]*\.md|README\.md", name)):
            raise RefsError(f"'{name}' cannot be used: a file name in lowercase letters, digits, '.', '_' and '-', "
                            f"ending in .md; the file stays in its folder")
        new = posixpath.join(posixpath.dirname(rel), name)
        if new == rel and title is None:
            raise RefsError("give a new name or a --title")
        target = folder / TEXT_DIR / new
        if new != rel and target.exists():
            raise RefsError(f"'{ref_id}' already has text/{new}")
        meta, body = frontmatter.split(path.read_text(encoding="utf-8"))
        if title is not None:
            if not title.strip():
                raise RefsError("the title is empty")
            meta["title"] = title.strip()
        target.write_text(frontmatter.join(meta, body), encoding="utf-8", newline="\n")
        if new != rel:
            path.unlink()
        changed: set[str] = set()
        if new != rel:
            # Links from the reference's own files, written from where each file sits.
            for md in [*(folder / n for n in TOP_FILES), *sorted((folder / TEXT_DIR).rglob("*.md"))]:
                if not md.is_file():
                    continue
                at = md.relative_to(folder).as_posix()
                text = md.read_text(encoding="utf-8")
                moved = _retarget(text, at, f"{TEXT_DIR}/{rel}", f"{TEXT_DIR}/{new}")
                file_meta, file_body = frontmatter.split(moved) if moved.startswith("---") else ({}, moved)
                added = file_meta.get(ADDED_LINKS)
                if isinstance(added, list):  # the links put on its pages say where they lead
                    for entry in added:
                        to = str(entry.get("to", "")) if isinstance(entry, dict) else ""
                        if to == rel or to.startswith(rel + "#"):
                            entry["to"] = new + to[len(rel):]
                    moved = frontmatter.join(file_meta, file_body)
                if moved != text:
                    md.write_text(moved, encoding="utf-8", newline="\n")
                    changed.add(at)
            # The units and order of index.md.
            index = folder / INDEX_FILE
            if index.is_file():
                index.write_text(index.read_text(encoding="utf-8").replace(f"({TEXT_DIR}/{rel})", f"({TEXT_DIR}/{new})")
                                 .replace(f"(<{TEXT_DIR}/{rel}", f"(<{TEXT_DIR}/{new}")
                                 .replace(f"({TEXT_DIR}/{rel}#", f"({TEXT_DIR}/{new}#"), encoding="utf-8", newline="\n")
            # ref: links from the other references of this library.
            pattern = re.compile(rf"(ref:{re.escape(ref_id)}#){re.escape(rel)}(?=[#/)>\s]|$)")
            for other in _ref_folders(self.root):
                if other.name == ref_id:
                    continue
                for md in [*(other / n for n in TOP_FILES), *sorted((other / TEXT_DIR).rglob("*.md"))]:
                    if md.is_file():
                        text = md.read_text(encoding="utf-8")
                        moved = pattern.sub(lambda m: m.group(1) + new, text)
                        if moved != text:
                            md.write_text(moved, encoding="utf-8", newline="\n")
                            changed.add(f"{other.name}/{md.relative_to(other).as_posix()}")
                            self.index(other.name)
        order = [new if item == rel else item for item in contents_order((folder / INDEX_FILE).read_text(encoding="utf-8"))] \
            if (folder / INDEX_FILE).is_file() else None
        write_index(folder, order)
        return {"ref": ref_id, "from": f"{TEXT_DIR}/{rel}", "to": f"{TEXT_DIR}/{new}", **({"title": meta["title"]} if title else {}),
                "links_changed_in": sorted(changed), "sections": self.index(ref_id)}

    def links(self, ref_id: str, file: str | None = None) -> dict:
        """What a reference, or one of its files, links to, and what links to it: each with where the link is."""
        self._ref(ref_id)
        query = "SELECT ref_id, file, heading, target, fragment, line FROM ref_links WHERE ref_id = ?"
        rows = self.db.execute(query + (" AND file = ?" if file else "") + " ORDER BY rowid",
                               (ref_id, file) if file else (ref_id,)).fetchall()
        outgoing = [{"from": {"file": row["file"], "heading": row["heading"]}, "to": self.resolve(row["target"], row["fragment"]),
                     "line": row["line"]} for row in rows]
        incoming = []
        for row in self.db.execute("SELECT ref_id, file, heading, target, fragment, line FROM ref_links "
                                   "WHERE target = ? ORDER BY ref_id, rowid", (ref_id,)):
            landing = self.resolve(row["target"], row["fragment"])
            if file is not None and landing.get("file") != file:
                continue
            if file is None and row["ref_id"] == ref_id:
                continue  # a reference's links among its own files are its outgoing ones
            incoming.append({"from": {"ref": row["ref_id"], "file": row["file"], "heading": row["heading"]},
                             "to": landing, "line": row["line"]})
        return {"ref": ref_id, **({"file": file} if file else {}), "links_to": outgoing, "linked_from": incoming}

    def broken_links(self) -> list[dict]:
        """Links into collected references that name a file or section those references do not have."""
        broken = []
        for row in self.db.execute("SELECT ref_id, file, heading, target, fragment, line FROM ref_links "
                                   "WHERE fragment != '' AND target IN (SELECT id FROM refs) ORDER BY ref_id, rowid"):
            landing = self.resolve(row["target"], row["fragment"])
            if "problem" in landing:
                broken.append({"ref": row["ref_id"], "file": row["file"], "line": row["line"],
                               "problem": landing["problem"]})
        return broken

    def not_collected(self) -> list[dict]:
        """References that others link to but that are not in the library yet, with what links to them."""
        rows = self.db.execute(
            "SELECT DISTINCT l.target, l.ref_id FROM ref_links l WHERE l.target NOT IN (SELECT id FROM refs) "
            "ORDER BY l.target, l.ref_id"
        ).fetchall()
        missing: dict[str, list[str]] = {}
        for row in rows:
            missing.setdefault(row["target"], []).append(row["ref_id"])
        return [{"ref": target, "used_by": users} for target, users in missing.items()]

    def _text_path(self, ref_id: str, file: str) -> Path:
        """The markdown file a section is in: a text file, or index.md for the catalogue entry."""
        folder = self.ref_dir(ref_id)
        if file == CATALOGUE_FILE:
            return folder / INDEX_FILE
        if file in TOP_FILES and (folder / file).is_file():
            return folder / file
        return folder / TEXT_DIR / file

    def figure_count(self, ref_id: str) -> int:
        return self.db.execute("SELECT COUNT(*) FROM figures WHERE ref_id = ?", (ref_id,)).fetchone()[0]

    def get(self, section: str) -> dict:
        row = self.db.execute(
            """
            SELECT s.key, s.ref_id, s.position, s.file, s.content, s.based_on, s.url, s.role, f.heading, f.body
            FROM sections s JOIN sections_fts f ON f.rowid = s.id WHERE s.key = ?
            """,
            (section.strip().lower(),),
        ).fetchone()
        if row is None:
            raise RefsError(
                f"no section with id '{section}'. An id follows a section's file and heading, so it changes "
                f"only if those were renamed or the reference was removed; search again to find it"
            )
        ref = self._ref(row["ref_id"])
        neighbours = {
            r["position"]: r["key"]
            for r in self.db.execute(
                "SELECT key, position FROM sections WHERE ref_id = ? AND position >= 0 AND position IN (?, ?)",
                (row["ref_id"], row["position"] - 1, row["position"] + 1),
            )
        }
        view = self._view(row["ref_id"], row["file"], row["heading"])
        return {
            "section": row["key"],
            **{key: ref[key] for key in ("ref", "library", "kind", "title", "author", "url", "added",
                                         "part_of", "details", "link_only") if key in ref},
            **_label(row),
            **({"role": row["role"]} if row["role"] else {}),
            "locator": locator(row["file"], row["heading"]),
            "path": str(self._text_path(row["ref_id"], row["file"])),
            **({"view": view} if view else {}),
            "previous": neighbours.get(row["position"] - 1),
            "next": neighbours.get(row["position"] + 1),
            "text": row["body"],
        }

    def _matches(self, fts: str, table: str, columns: str, weights: str, terms: list[str], kind: str | None,
                 ref_id: str | None, limit: int, match_all: bool, role: str | None = None,
                 where: dict[str, str] | None = None, uses: str | None = None,
                 extra: str = "", uses_as: str | None = None,
                 weight: str = "1") -> list[tuple[sqlite3.Row, list[str]]]:
        """Rows of `table` matching the query through its full-text index `fts`, each with the words it lacks.

        Rows containing every word come first, then those containing at least half of them, the
        rows with more of the words first. A row that only shares a stray word with the query is
        left out, so a search for something the library does not cover comes back short or empty
        instead of full. Within one reference (`ref_id`) the question is what that reference says
        on the topic, so when none of its rows holds half the words, those holding the most of them
        are returned instead of nothing. Across references, no one of them or of their files crowds out the rest.
        """
        clause, params = _where_sql(where, uses, uses_as)
        if role is not None:
            clause += " AND x.role = :role"
        clause += extra
        wanted = limit
        if ref_id is None:
            limit = max(limit, _POOL)

        def run(every_word: bool, limit: int) -> list[sqlite3.Row]:
            return self.db.execute(
                f"""
                SELECT x.id, x.key, x.ref_id, x.file, x.url, r.title, r.kind, r.link_only, r.library, {columns},
                       bm25({fts}, {weights}) * {weight} AS rank
                FROM {fts}
                JOIN {table} x ON x.id = {fts}.rowid
                JOIN refs r ON r.id = x.ref_id
                WHERE {fts} MATCH :query
                  AND (:kind IS NULL OR r.kind = :kind)
                  AND (:ref IS NULL OR x.ref_id = :ref) {clause}
                ORDER BY rank LIMIT :limit
                """,
                {"query": _fts_query(terms, every_word), "kind": kind, "ref": ref_id, "limit": limit,
                 "role": (role or "").strip().lower(), **params},
            ).fetchall()

        rows: list[tuple[sqlite3.Row, list[str]]] = [(row, []) for row in run(True, limit)]
        if not match_all and len(terms) > 1 and len(rows) < limit:
            found = {row["key"] for row, _ in rows}
            partial = [row for row in run(False, limit * _CANDIDATES_PER_RESULT) if row["key"] not in found]
            has: dict[int, set[str]] = {row["id"]: set() for row in partial}
            marks = ",".join("?" * len(has))
            for term in terms if has else []:
                for hit in self.db.execute(
                    f"SELECT rowid FROM {fts} WHERE {fts} MATCH ? AND rowid IN ({marks})", (f'"{term}"', *has)
                ):
                    has[hit[0]].add(term)
            enough = (len(terms) + 1) // 2
            if ref_id is not None and has:
                enough = min(enough, max(len(words) for words in has.values()))
            # The candidates come best bm25 first; a stable sort keeps that order among rows with as many words.
            partial = sorted((row for row in partial if len(has[row["id"]]) >= max(enough, 1)),
                             key=lambda row: -len(has[row["id"]]))
            rows += [(row, [term for term in terms if term not in has[row["id"]]]) for row in partial]
        return rows[:wanted] if ref_id is not None else _spread(rows, wanted)

    def _found(self, query: str, what: str, results: list[dict], not_indexed: list[dict]) -> dict:
        found = {"query": query, "results": results}
        if not results:
            found["note"] = f"Nothing in the library matches these words. Try other words, or add a source on the topic."
        elif all("missing_words" in result for result in results):
            found["note"] = (f"No {what} contains all of these words. Each result lists the words it lacks under "
                             "`missing_words`, so check it is about the topic before relying on it.")
        if not_indexed:
            found["not_indexed"] = not_indexed  # these references were not searched
        return found

    def search(self, query: str, kind: str | None = None, ref_id: str | None = None,
               limit: int = 10, match_all: bool = False, role: str | None = None,
               where: dict[str, str] | None = None, uses: str | None = None, uses_as: str | None = None) -> dict:
        """Search the text of the library. Results are sections, best match first."""
        if ref_id is not None:
            self._ref(ref_id)
        not_indexed = self._unindexed()
        rows = self._matches(
            "sections_fts", "sections",
            "x.content, x.based_on, x.role, sections_fts.heading AS heading, "
            "snippet(sections_fts, 1, '', '', ' … ', 40) AS snippet",
            # Twice as many as asked for, since copies of one work held by several courses come back as one.
            "5.0, 1.0, 3.0", _terms(query), kind, ref_id, limit * 2, match_all, role, where, uses,
            # A page that only points at the slide its build completes says nothing of its own: find that slide.
            extra=f" AND sections_fts.body NOT LIKE '%{BUILD_POINTER}%'", uses_as=uses_as,
            weight="x.weight",
        )
        results = []
        for row, missing in rows:
            view = self._view(row["ref_id"], row["file"], row["heading"])
            results.append({
                "section": row["key"],
                "ref": row["ref_id"],
                "library": row["library"],
                "kind": row["kind"],
                "title": row["title"],
                **_label(row),
                **({"role": row["role"]} if row["role"] else {}),
                "locator": locator(row["file"], row["heading"]),
                "path": str(self._text_path(row["ref_id"], row["file"])),
                **({"view": view} if view else {}),
                "snippet": " ".join(row["snippet"].split()),
                # bm25 is "lower is better"; flip it so a higher score means a better match.
                "score": round(-row["rank"], 3),
                **({"missing_words": missing} if missing else {}),
                **({"link_only": True} if row["link_only"] else {}),
            })
        return self._found(query, "section", self._one_per_work(results)[:limit], not_indexed)

    def _one_per_work(self, results: list[dict]) -> list[dict]:
        """Results with each section of a work given once: a copy's match is dropped, and the copy's reference
        listed under `also_in` of the first match from that work."""
        copies = self.copies()
        if not copies:
            return results
        kept: list[dict] = []
        first: dict[tuple, dict] = {}
        for result in results:
            group = frozenset([result["ref"], *copies.get(result["ref"], [])])
            place = (group, result["locator"])
            if result["ref"] in copies and place in first:
                also = first[place].setdefault("also_in", [])
                if result["ref"] not in also:
                    also.append(result["ref"])
                continue
            first[place] = result
            kept.append(result)
        return kept

    # ---- figures --------------------------------------------------------------------

    def _figure(self, row: sqlite3.Row) -> dict:
        view = self._view(row["ref_id"], row["file"], row["place"])
        return {
            "figure": row["key"],
            "ref": row["ref_id"],
            "library": row["library"],
            "kind": row["kind"],
            "title": row["title"],
            "where": row["place"],
            "image": str(self.ref_dir(row["ref_id"]) / row["image"]),
            **({"view": view} if view else {}),
            **({"url": row["url"]} if row["url"] else {}),
            # Until someone has looked at it, a figure is known only by the text that surrounded it.
            "described": bool(row["described"]),
            **({"description": row["description"]} if row["described"] else {}),
            "context": row["context"],
        }

    def search_figures(self, query: str, kind: str | None = None, ref_id: str | None = None,
                       limit: int = 10, match_all: bool = False, where: dict[str, str] | None = None) -> dict:
        """Search the library's pictures by where they appeared, the text around them, and their descriptions."""
        if ref_id is not None:
            self._ref(ref_id)
        not_indexed = self._unindexed()
        rows = self._matches(
            "figures_fts", "figures",
            "x.image, x.described, figures_fts.place AS place, figures_fts.context AS context, "
            "figures_fts.description AS description",
            "3.0, 1.0, 4.0", _terms(query), kind, ref_id, limit, match_all, where=where,
        )
        results = [
            {**self._figure(row), "score": round(-row["rank"], 3), **({"missing_words": missing} if missing else {})}
            for row, missing in rows
        ]
        return self._found(query, "figure", results, not_indexed)

    def _figure_row(self, key: str) -> sqlite3.Row:
        row = self.db.execute(
            """
            SELECT x.id, x.key, x.ref_id, x.file, x.label, x.image, x.described, x.url, r.title, r.kind, r.library,
                   f.place, f.context, f.description
            FROM figures x JOIN figures_fts f ON f.rowid = x.id JOIN refs r ON r.id = x.ref_id
            WHERE x.key = ?
            """,
            (key.strip().lower(),),
        ).fetchone()
        if row is None:
            raise RefsError(f"no figure with id '{key}'; find figures with `course refs search \"<words>\" --figures`")
        return row

    def figure(self, key: str) -> dict:
        """Everything about one figure, including what is needed to credit it."""
        row = self._figure_row(key)
        ref = self._ref(row["ref_id"])
        figure = self._figure(row)
        return {
            **figure,
            **{name: ref[name] for name in ("author", "url") if ref.get(name) and name not in figure},
            "path": str(self.ref_dir(row["ref_id"]) / TEXT_DIR / row["file"]),
        }

    def describe_figure(self, key: str, description: str, *, reindex: bool = True) -> dict:
        """Record what a figure shows, written by someone who has looked at it.

        With `reindex` False the page is written but the search index is left for the caller to rebuild, as
        describe_figures does once for many figures; the result is then only the figure, its reference and whether
        it was found decorative."""
        row = self._figure_row(key)
        description = " ".join(description.split())
        if not description:
            raise RefsError("the description is empty")
        path = self.writable(row["ref_id"]) / TEXT_DIR / row["file"]
        text = path.read_text(encoding="utf-8")
        meta, body = frontmatter.split(text)
        folder = self.ref_dir(row["ref_id"])

        def is_this(match: re.Match) -> bool:
            target = unquote(match.group(2) or match.group(3))
            return Path(os.path.normpath(path.parent / target)) == folder / row["image"]

        match = next((match for match in _PICTURE.finditer(body) if is_this(match)), None)
        if match is None:
            raise RefsError(f"{path}: the picture {row['image']} is no longer in this file; run `course refs reindex`")
        alt = f"{DESCRIBED} {description}".replace("[", "(").replace("]", ")")
        body = body[:match.start()] + match.group(0).replace(f"![{match.group(1)}]", f"![{alt}]", 1) + body[match.end():]
        path.write_text(frontmatter.join(meta, body), encoding="utf-8", newline="\n")
        if not reindex:
            return {"figure": key, "ref": row["ref_id"], "decorative": is_decorative(description)}
        spread_descriptions(folder, {row["image"]})
        self.index(row["ref_id"])
        if is_decorative(description):  # no longer a figure, so no longer found
            return {"figure": key, "ref": row["ref_id"], "decorative": True,
                    "image": str(folder / row["image"]), "path": str(path)}
        return self.figure(key)

    def describe_figures(self, entries: list) -> dict:
        """Record many figures' descriptions, each {"figure", "description"}, in the order given, and rebuild the
        search index of each reference they touched once at the end. A figure that cannot be described is listed
        under `failed` with its error, and the others still are."""
        applied, decorative = 0, 0
        failed: list[dict] = []
        touched: list[str] = []
        for number, entry in enumerate(entries):
            where = entry if isinstance(entry, dict) else {}
            key, description = where.get("figure"), where.get("description")
            try:
                if not isinstance(entry, dict):
                    raise RefsError(f"entry {number} is not an object with \"figure\" and \"description\"")
                if not isinstance(key, str) or not key:
                    raise RefsError("\"figure\" must be a figure id from a figure search")
                if not isinstance(description, str):
                    raise RefsError("\"description\" must be text")
                result = self.describe_figure(key, description, reindex=False)
            except RefsError as exc:
                failed.append({"figure": key, "error": str(exc)})
                continue
            applied += 1
            decorative += bool(result["decorative"])
            if result["ref"] not in touched:
                touched.append(result["ref"])
        for ref_id in touched:
            spread_descriptions(self.ref_dir(ref_id))
            self.index(ref_id)
        return {"applied": applied, "decorative": decorative, "failed": failed, "refs": touched}
