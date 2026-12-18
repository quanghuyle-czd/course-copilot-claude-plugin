"""Reading material in other formats as markdown: PDFs, slide decks, Word files, web pages, notebooks, code.

`course convert`, `course adopt` and `course add --from` use it to bring a course's own material in. The original
is kept under raw/ and the text says where it came from.
"""

import re
from dataclasses import dataclass

from course_copilot.errors import CourseCopilotError

# Smaller pictures are icons, bullets and tracking pixels, not figures anyone would look for.
MIN_FIGURE_BYTES = 2000

_PAGE_HEADING = re.compile(r"^## Page (\d+)\s*$", re.MULTILINE)


class ConvertError(CourseCopilotError):
    """A file or page that cannot be read as text."""


@dataclass
class Document:
    """One source file converted to markdown."""

    path: str  # where it goes under text/, always ending in .md
    markdown: str
    title: str | None = None
    source: str | None = None  # the original, a path under raw/ (written as `original`), or a URL when none is stored
    content: str = "extracted"  # "extracted" (the source's own words) or "described" (an account of it)
    based_on: str | None = None  # for described text: what it was written from
    url: str | None = None  # where this file is online, when it spans several pages
    meta: dict | None = None  # anything else worth recording in the file's metadata block


def page_blocks(markdown: str) -> dict[int, str]:
    """A paged text's "## Page N" sections, heading included, by page number."""
    starts = list(_PAGE_HEADING.finditer(markdown))
    return {int(match.group(1)): markdown[match.start():(starts[i + 1].start() if i + 1 < len(starts) else len(markdown))]
            for i, match in enumerate(starts)}
