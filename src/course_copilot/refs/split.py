"""Turn markdown into sections small enough to search and to read in one go."""

import re
from dataclasses import dataclass

from course_copilot.markdown import fenced_lines

# About 1,500 tokens: long enough to keep an explanation whole, short enough to quote back.
MAX_SECTION_CHARS = 6000

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)(?:\s+#+)?\s*$")
_BLANK_LINES = re.compile(r"\n\s*\n")


@dataclass
class Section:
    file: str  # markdown file the section comes from, relative to the reference's text/ folder
    heading: str  # heading path, e.g. "Chapter 2 > Sampling"; empty when there is none
    body: str


def split_long(text: str, max_chars: int = MAX_SECTION_CHARS) -> list[str]:
    """Split text at paragraph breaks so no part exceeds `max_chars`."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    parts: list[str] = []
    current = ""
    for para in _BLANK_LINES.split(text):
        # A single paragraph longer than the limit has no good break point; cut it.
        while len(para) > max_chars:
            if current:
                parts.append(current)
                current = ""
            parts.append(para[:max_chars])
            para = para[max_chars:]
        if not para:
            continue
        if current and len(current) + len(para) + 2 > max_chars:
            parts.append(current)
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current:
        parts.append(current)
    return parts


def first_heading(text: str) -> str | None:
    """The first heading in the text, whatever its level."""
    for line, code in fenced_lines(text.splitlines()):
        match = None if code else _HEADING.match(line)
        if match:
            return match.group(2).strip()
    return None


def split_markdown(text: str, file: str) -> list[Section]:
    """One section per heading, labelled with the full heading path."""
    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    lines: list[str] = []

    def flush() -> None:
        heading = " > ".join(title for _, title in stack)
        for part in split_long("\n".join(lines)):
            sections.append(Section(file=file, heading=heading, body=part))
        lines.clear()

    for line, code in fenced_lines(text.splitlines()):
        match = None if code else _HEADING.match(line)
        if match is None:
            lines.append(line)
            continue
        flush()
        level = len(match.group(1))
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, match.group(2).strip()))
    flush()
    return sections
