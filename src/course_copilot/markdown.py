"""Small helpers for reading and writing markdown links."""

import re
from collections.abc import Callable, Iterable, Iterator
from urllib.parse import unquote

# The line that opens a code block: three or more ` or ~, at the line's start or after a list item's marker ("- ```sql",
# "1. ```"). Backticks with another one after them on the line are inline code.
_FENCE = re.compile(r"\s*(?:(?:[-*+]|\d{1,9}[.)])\s+)*(`{3,}(?=[^`]*$)|~{3,})")
LINK = re.compile(r"\[[^\]]*\]\(\s*(?:<([^>]+)>|([^)\s]+))(?:\s+\"[^\"]*\")?\s*\)")
_METADATA = re.compile(r"\A---[ \t]*\r?\n.*?^---[ \t]*$", re.MULTILINE | re.DOTALL)


_H1 = re.compile(r"^#[ \t]+(.+?)[ \t#]*$", re.MULTILINE)


def _fence_states(lines: Iterable[str]) -> Iterator[tuple[str, str]]:
    """Each line, and what it is to a code block: "open" and "close" for its fences, "code" between, "" outside.

    A block is closed by a line holding only its own fence: the same character, at least as many of them. One that
    is never closed runs to the end, as markdown has it.
    """
    fence = ""  # the fence that opened the block we are in
    for line in lines:
        if fence:
            mark = line.strip()
            closes = len(mark) >= len(fence) and not mark.strip(fence[0])
            yield line, "close" if closes else "code"
            fence = "" if closes else fence
        else:
            opening = _FENCE.match(line)
            fence = opening.group(1) if opening else ""
            yield line, "open" if fence else ""


def fenced_lines(lines: Iterable[str]) -> Iterator[tuple[str, bool]]:
    """Each line, and whether it belongs to a fenced code block: the code, or the fences around it."""
    return ((line, bool(state)) for line, state in _fence_states(lines))


def fenced_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of each fenced code block in the text. One that is never closed is not given: whoever skips
    code would skip all the rest of the text."""
    spans = []
    start = at = 0
    for line, state in _fence_states(text.splitlines(keepends=True)):
        if state == "open":
            start = at
        at += len(line)
        if state == "close":
            spans.append((start, at - len(line) + len(line.rstrip("\r\n"))))
    return spans


def without_fenced(text: str, keep_length: bool = False) -> str:
    """The text with its fenced code blocks taken out or, with `keep_length`, blanked, so positions stay the same."""
    parts, done = [], 0
    for start, end in fenced_spans(text):
        parts += [text[done:start], re.sub(r"[^\n]", " ", text[start:end]) if keep_length else ""]
        done = end
    return "".join(parts) + text[done:]


def first_h1(text: str) -> str | None:
    """The text of the first top-level heading, ignoring fenced code."""
    match = _H1.search(without_fenced(text))
    return match.group(1).strip() if match else None


def with_title(text: str, title: str) -> str:
    """The text with `title` as its first top-level heading.

    A heading that is plainly the text's own title, the only one of its level and with nothing before it, is replaced.
    Where there are several, as in a Word file whose sections are all top level, the first may be a section's, so the
    title is added above it and nothing is lost.
    """
    fenced = fenced_spans(text)
    headings = [match for match in _H1.finditer(text)
                if not any(start <= match.start() < end for start, end in fenced)]
    if headings and same_words(headings[0].group(1), title):
        return text
    if len(headings) == 1 and not text[:headings[0].start()].strip():
        return f"# {title}{text[headings[0].end():]}"
    return f"# {title}\n\n{text.lstrip()}"


def same_words(one: str, other: str) -> bool:
    """Whether two titles say the same thing, whatever their emphasis marks, spacing and case."""
    def plain(text: str) -> str:
        return " ".join(re.sub(r"[*_`]", "", text).split()).casefold()

    return plain(one) == plain(other)


def link_target(path: str) -> str:
    """Angle brackets keep a link valid when the path has spaces or parentheses."""
    return f"<{path}>" if re.search(r"[\s()<>]", path) else path


def link(label: str, path: str) -> str:
    label = label.replace("[", "\\[").replace("]", "\\]")
    return f"[{label}]({link_target(path)})"


def _relative_links(text: str) -> Iterator[tuple[re.Match, str, str]]:
    """(match, path, fragment) for each link to a file in this repo, ignoring the metadata block and fenced code."""
    skip = fenced_spans(text)
    if metadata := _METADATA.match(text):
        skip.append(metadata.span())
    for match in LINK.finditer(text):
        if any(start <= match.start() < end for start, end in skip):
            continue
        raw = match.group(1) or match.group(2)
        path, _, fragment = raw.partition("#")
        path = unquote(path)
        # ref: points into the reference library by id, not at a file of this repo; `course links --ref` follows it.
        if not path or "://" in path or path.startswith(("/", "mailto:", "tel:", "ref:")):
            continue
        yield match, path, fragment


# A link whose target has a space and no angle brackets: markdown does not read it as a link at all.
_SPACED_LINK = re.compile(r"\]\(\s*(?!<)([^)\s]+\s+[^)\s\"'(][^)]*?)\s*\)")


def spaced_links(text: str) -> list[str]:
    """Each link target with an unescaped space in it, ignoring the metadata block and fenced code."""
    skip = fenced_spans(text)
    if metadata := _METADATA.match(text):
        skip.append(metadata.span())
    return [match.group(1) for match in _SPACED_LINK.finditer(text)
            if not any(start <= match.start() < end for start, end in skip)]


def relative_links(text: str) -> list[str]:
    """The path of every relative link in a markdown file, without any `#fragment`."""
    return [path for _, path, _ in _relative_links(text)]


def rewrite_links(text: str, change: Callable[[str], str | None]) -> str:
    """Pass each relative link's path through `change`; a path it returns replaces the old one."""
    parts: list[str] = []
    done = 0
    for match, path, fragment in _relative_links(text):
        new = change(path)
        if new is None or new == path:
            continue
        group = 1 if match.group(1) else 2
        start, end = match.span(group)
        if group == 1:  # take the angle brackets too; link_target adds them back when needed
            start, end = start - 1, end + 1
        target = f"{new}#{fragment}" if fragment else new
        parts += [text[done:start], link_target(target)]
        done = end
    return "".join(parts) + text[done:]


_HEADING_LINE = re.compile(r"^(#{1,6})\s+(.+?)(?:\s+#+)?\s*$")


def first_heading(text: str) -> str | None:
    """The first heading in the text, whatever its level, leaving out lines in code blocks."""
    for line, code in fenced_lines(text.splitlines()):
        match = None if code else _HEADING_LINE.match(line)
        if match:
            return match.group(2).strip()
    return None
