"""Reference library: courses, books and web pages, readable as markdown and searchable.

The library is shared by every course and lives outside any course repo, in
$COURSE_REFS_DIR or ~/.course-copilot/refs. Each reference is one folder:

    <ref-id>/
        context.md    what it is (its metadata) and what to know about it, read first
        style.md      for a course, how it is taught (`course refs style`), read next
        index.md      its text files in order, written by the tool alone
        text/         the reference converted to markdown, one file per source file
        raw/          the original files, untouched
        media/        pictures pulled out of the originals, each shown in the page it is on

Those files are the source of truth. refs.db beside them is only a full-text
search index and can be rebuilt at any time with `course refs reindex`.

A source that is hosted elsewhere and not worth storing, such as a video, is a
link-only reference: no raw/, a context.md pointing at its URL and holding a summary
and outline, and under text/ a transcript.md if there is one.

Every file under text/ says in its metadata whether it is `extracted` (the source's
own words: parsed text, a transcript) or `described` (someone's account of the
source: a summary, a description of a diagram). A described file also says what
it is based on, and is left out of search until it does.

A picture is a figure: a line `![alt](../media/...)` in its page's text, found by
the text around it. Its alt text stays empty until someone looks at it; what they
write starts with "Described:", to keep it apart from the source's own words, and
"Described: decorative" means it carries nothing and is no longer a figure.
"""

from pathlib import Path

from course_copilot.errors import CourseCopilotError
from course_copilot.ids import ID_PATTERN  # noqa: F401  (a reference id is also its folder name)

KINDS = ("course", "book", "article", "webpage", "video", "audio", "other")
# A shared library files each reference under the folder for its kind, so courses and books are scanned apart.
KIND_FOLDERS = {"course": "courses", "book": "books", "article": "articles", "webpage": "webpages",
                "video": "videos", "audio": "audio", "other": "other"}

# Whether a text file holds the source's own words or someone's account of them.
# transcribed: the source's own words, read off its page by someone who looked at it (a page fixed with
# `course refs fix`), rather than taken from the file by the tool.
CONTENT_LABELS = ("extracted", "described", "transcribed")

# What a described file was written from: a transcript, the source's own description,
# someone's notes, or looking at the thing itself (a slide, a figure, the video).
BASES = ("transcript", "description", "notes", "viewing")


class RefsError(CourseCopilotError):
    """A problem with the reference library or with a source being added to it."""


def default_library_dir() -> Path:
    return Path.home() / ".course-copilot" / "refs"
