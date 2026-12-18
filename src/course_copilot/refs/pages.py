"""Tidy the text of a PDF's pages without changing its words.

A PDF made from slides repeats itself: a running footer (date, deck, page number) on every page,
and "builds", where one slide is saved once per step as its bullets appear, so the same text comes
three or four times. Its title lands wherever the PDF stored it, often mid-page, and its bullets
are glyphs. This keeps the source's own words and every page's heading, so links to a page still
land, but says each thing once:

- lines that repeat on most pages (the running footer or header) are dropped, and recorded once;
- on slides, a page that is an earlier build of the next keeps only its title and a pointer to the
  page that completes it;
- on slides, the title (the one line in the largest type) comes first, in bold;
- on slides, bullet glyphs become markdown list items;
- lines set in a monospaced font, two or more together, become a fenced code block, indentation kept.
"""

import re
from collections import Counter
from dataclasses import dataclass, field

# A running footer carries the page's number and is on at least this share of pages; a running header
# without one is the same on nearly every page. A line repeated less often is content, such as a table
# row of an example that the slides keep showing.
FOOTER_SHARE = 0.2
HEADER_SHARE = 0.9
# A line ending in its own page's number on this many pages is a footer however rare: a deck often has
# several footers, one per lecture, and content does not end in the page's number page after page.
MIN_NUMBERED_PAGES = 3
_DATE = re.compile(r"(?:(?:January|February|March|April|May|June|July|August|September|October|November|December)"
                   r"\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})")
MIN_PAGES_FOR_FOOTER = 4
# The title is the one line in type at least this much larger than the page's most common size.
TITLE_SCALE = 1.2
MAX_TITLE_CHARS = 120

_BULLET = re.compile(r"^\s*([▪•●■◆✦➢➤►✔✓🙗◼◾])\s*")
_SUB_BULLET = re.compile(r"^\s*([○◦▫□–])\s+")


@dataclass
class Page:
    """One page as read: its number, its text, and the size of the type of each run of text on it."""

    number: int
    text: str
    sizes: list[tuple[float, str]] = field(default_factory=list)  # (type size, text of the run)
    mono: list[str] = field(default_factory=list)  # the runs set in a monospaced font: code
    bottom: list[str] = field(default_factory=list)  # the runs in the bottom band of the page, where footers sit


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _footer_key(line: str, number: int) -> tuple[str, bool]:
    """A line without the page's own number at its end, and whether it had it: "... Joins 5" on page 5."""
    words = " ".join(line.split())
    match = re.fullmatch(r"(.*?)\s*\b(\d+)", words)
    if match and int(match.group(2)) == number:
        return match.group(1), True
    return words, False


def running_lines(pages: list[Page], slides: bool = False) -> list[tuple[str, bool]]:
    """The lines that repeat on most pages, a running footer or header, in the order first seen: each as
    its text without the page number, and whether it carries the page's number. A footer that does only
    stands for lines that do, so a deck's title "Aggregates" is kept though its footer is "Aggregates 59".

    On slides only a footer with the page's number counts: a line on every slide without one may as
    well be content, such as an example table the slides keep showing.
    """
    if len(pages) < MIN_PAGES_FOR_FOOTER:
        return []
    numbered: Counter = Counter()
    plain: Counter = Counter()
    order: list[str] = []
    for page in pages:
        keys = {_footer_key(line, page.number) for line in _lines(page.text)}
        for key, had_number in keys:
            (numbered if had_number else plain)[key] += 1
            if key not in order:
                order.append(key)
    share = max(MIN_NUMBERED_PAGES, FOOTER_SHARE * len(pages))
    footers = {key for key, count in numbered.items()
               if count >= MIN_NUMBERED_PAGES and (re.search(r"[^\W\d_]{2}", key) or (not key and count >= share))}
    headers = set() if slides else {key for key, count in plain.items()
                                    if count >= max(MIN_PAGES_FOR_FOOTER, HEADER_SHARE * len(pages))
                                    and re.search(r"[^\W\d_]{2}", key)}
    # A footer split over two lines leaves its date on a line of its own, page after page.
    dates = {key for key, count in plain.items() if count >= share and _DATE.fullmatch(key)}
    found = [(key, True) for key in order if key in footers]
    found += [(key, False) for key in order if key in headers | dates]
    return [(key, numbered_) for key, numbered_ in found if len(key) <= MAX_TITLE_CHARS]


def _from(line: str, runs: list[str]) -> bool:
    """Whether every character of the line, spacing aside, comes from these runs of text."""
    bare = "".join(line.split())
    return bool(bare) and bare in "".join("".join(run.split()) for run in runs)


def _number_free(line: str) -> str:
    return " ".join(re.sub(r"\d+", "#", line).split())


def _footer_like(line: str, number: int) -> bool:
    """A line carrying its page's number or a date, as a footer does; a label or table row low on a slide does not."""
    return bool(_DATE.search(line)) or str(number) in re.findall(r"\d+", line)


def footer_band_lines(pages: list[Page]) -> set[str]:
    """Lines drawn in the bottom band of the page, carrying the page's number or a date, that repeat, numbers
    aside, on several pages: a footer however the converter ordered it ("186 ... February 28, 2025 Indexes")."""
    seen: Counter = Counter()
    for page in pages:
        seen.update({_number_free(line) for line in _lines(page.text)
                     if _from(line, page.bottom) and _footer_like(line, page.number)})
    return {key for key, count in seen.items() if count >= MIN_NUMBERED_PAGES and len(key) <= MAX_TITLE_CHARS
            and (re.search(r"[^\W\d_]{2}", key) or set(key) <= {"#", " "})}


def slide_title(page: Page) -> str | None:
    """The page's title: the one line set in the largest type, clearly larger than the rest."""
    sized = [(round(size, 1), text.strip()) for size, text in page.sizes if text.strip()]
    if not sized:
        return None
    largest = max(size for size, _ in sized)
    usual = Counter(size for size, _ in sized).most_common(1)[0][0]
    if largest < TITLE_SCALE * usual:
        return None
    parts = [text for size, text in sized if size == largest]
    title = " ".join(" ".join(parts).split())
    lines = {" ".join(line.split()) for line in _lines(page.text)}
    # One line only: several lines in the largest type are headings of a document page, not a slide title.
    if not title or len(title) > MAX_TITLE_CHARS or (len(parts) > 1 and title not in lines):
        return None
    return title


_SQL = re.compile(r"\b(SELECT|FROM|WHERE|GROUP BY|CREATE TABLE|INSERT INTO|UPDATE|DELETE FROM|JOIN|HAVING|WITH)\b",
                  re.IGNORECASE)
_JAVA = re.compile(r"\b(public|private|class|void|import java|System\.out|new [A-Z]\w*\()")


def _code_lines(lines: list[str], mono: list[str]) -> list[bool]:
    """Which lines are code: every character of the line, spacing aside, comes from the page's monospaced runs."""
    if not mono:
        return [False] * len(lines)
    source = "".join("".join(run.split()) for run in mono)
    flags = []
    for line in lines:
        bare = "".join(line.split())
        # A lone bracket or semicolon counts too, so it does not split one query in two.
        flags.append(bool(bare) and bare in source and (len(bare) >= 2 or not bare.isalnum()))
    return flags


_PYTHON = re.compile(r"^\s*(import \w+|from \w+ import|def \w+\(|print\()", re.MULTILINE)


def _language(block: list[str]) -> str:
    """The block's language when it is plainly one: sql, java or python; none for a mix or for anything else."""
    text = "\n".join(block)
    found = {name for name, seen in (("java", _JAVA.search(text)), ("python", _PYTHON.search(text)),
                                     ("sql", len(_SQL.findall(text)) >= 2)) if seen}
    return found.pop() if len(found) == 1 else ""


def _render(lines: list[str], slides: bool, mono: list[str]) -> str:
    """A page's lines as markdown: runs of code fenced, bullets as list items, stray headings escaped."""
    code = _code_lines(lines, mono)
    out: list[str] = []
    index = 0
    while index < len(lines):
        if code[index]:
            end = index
            last = index
            while end < len(lines) and (code[end] or not lines[end].strip()):
                if code[end]:
                    last = end
                end += 1
            # A blank line ends a block: two queries one after the other are two blocks.
            gap = next((i for i in range(index, last + 1) if not lines[i].strip()), None)
            if gap is not None and gap > index and any(code[gap:last + 1]):
                last = max(i for i in range(index, gap) if code[i])
            block = [line.rstrip() for line in lines[index:last + 1]]
            if sum(code[index:last + 1]) >= 2:
                indent = min(len(line) - len(line.lstrip()) for line in block if line.strip())
                body = [line[indent:] for line in block]
                out += [f"```{_language(body)}", *body, "```"]
                index = last + 1
                continue
        line = _bullets(lines[index], documents=not slides)
        # Page text is not markdown: stop a stray leading '#' from becoming a heading.
        if line.strip() or (out and out[-1].strip()):  # whitespace-only lines go, and blank runs become one
            out.append(re.sub(r"^(\s*)#", r"\1\\#", line) if line.strip() else "")
        index += 1
    return "\n".join(out).strip()


_DOCUMENT_BULLET = re.compile(r"^\s*([▪•●■◆])\s+")


def _bullets(line: str, documents: bool = False) -> str:
    if documents:  # in a document only glyphs that can be nothing but bullets; a dash may begin a sentence
        return _DOCUMENT_BULLET.sub("- ", line, count=1)
    if _BULLET.match(line):
        return _BULLET.sub("- ", line, count=1)
    if _SUB_BULLET.match(line):
        return _SUB_BULLET.sub("  - ", line, count=1)
    return line


_FOOTER_DATE = re.compile(r"\b(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d{1,2},? \d{4}"
                          r"|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})\b")


def _footer_note(lines: list[str], number: int) -> str:
    """A page's footer as one line, its date first and its page number left out: the same footer reads the
    same on every page, whatever its layout."""
    text = " ".join(word for word in " ".join(lines).split() if word != str(number))
    date = _FOOTER_DATE.search(text)
    rest = " ".join((_FOOTER_DATE.sub(" ", text) if date else text).split()).strip(" ·|-–")
    return " · ".join(part for part in (date.group(0) if date else "", rest) if part)


def tidy(pages: list[Page], slides: bool) -> tuple[list[str], dict]:
    """Each page as markdown under its own "## Page N" heading. The second value is kept for callers: always {}."""
    footers = set(running_lines(pages, slides))
    banded = footer_band_lines(pages)
    bodies: list[list[str]] = []
    titles: list[str | None] = []
    running: list[str] = []  # each page's footer, as one line, for the note where it changes
    for page in pages:
        kept, footer = [], []
        for line in page.text.splitlines():
            if line.strip() and _footer_key(line, page.number) in footers:
                footer.append(_footer_key(line, page.number)[0])
                continue
            if (line.strip() and _number_free(line) in banded and _from(line, page.bottom)
                    and _footer_like(line, page.number)):
                footer.append(_footer_key(line, page.number)[0])
                continue
            kept.append(line)
        running.append(_footer_note(footer, page.number))
        title = slide_title(page) if slides else None
        if title:
            for index, line in enumerate(kept):
                if " ".join(line.split()) == title:
                    del kept[index]
                    break
            else:
                title = None  # the title is not a line of its own; leave the text as it is
        bodies.append(kept)
        titles.append(title)

    # A build: every line of this page is on the next page too, which has more. Nothing of it is lost by
    # pointing at the last page of the run. Lines ending in their own page's number (a footer too rare to
    # be found above) are left out of the comparison, since they differ from page to page.
    def content(index: int) -> set[str]:
        number = pages[index].number
        return {" ".join(line.split()) for line in _lines("\n".join(bodies[index]))
                if not _footer_key(line, number)[1]}

    builds: dict[int, int] = {}
    if slides:
        for index in range(len(pages) - 2, -1, -1):
            mine, theirs = content(index), content(index + 1)
            # The same text on the next page also counts: the slide changed only in its pictures or animation.
            if mine and mine <= theirs and titles[index] == titles[index + 1]:
                builds[index] = builds.get(index + 1, index + 1)

    # Each run of builds, so every step can say which it is and what it adds: the order a slide reveals its
    # parts (a question, then its answer) is part of how it teaches.
    runs: dict[int, list[int]] = {}
    for index, last in builds.items():
        runs.setdefault(last, []).append(index)
    for last in runs:
        runs[last] = sorted(runs[last]) + [last]

    def step(index: int) -> str:
        last = builds[index]
        run = runs[last]
        number = run.index(index) + 1
        shown = content(index)
        before = content(run[run.index(index) - 1]) if number > 1 else set()
        new = [line for line in bodies[index] if " ".join(line.split()) in shown - before]
        head = (f"_An earlier build of the slide completed on page {pages[last].number} "
                f"(build {number} of {len(run)})._")
        if not new:
            return head + " _It adds no text: the slide changes only its pictures or animation._"
        what = "What it shows" if number == 1 else "What it adds"
        return f"{head} _{what}:_\n\n{_render(new, slides, pages[index].mono)}"

    # The running footer says what lecture, date or section a page belongs to: it is said once, on the first
    # page that shows it and wherever it changes, not on every page. An earlier build leaves it to its slide.
    notes: dict[int, str] = {}
    last_date, last_rest = "", ""
    for index, footer in enumerate(running):
        if not footer or index in builds:
            continue
        date = _FOOTER_DATE.match(footer)
        rest = footer[date.end():].lstrip(" ·") if date else footer
        # A page whose date was not read as part of its footer has the same footer, not a new one.
        if rest != last_rest or (date and date.group(0) != last_date):
            notes[index] = f"_Footer: {footer}_\n\n"
        last_rest, last_date = rest, date.group(0) if date else last_date

    blocks = []
    for index, page in enumerate(pages):
        text = _render(bodies[index], slides, page.mono)
        head = f"**{titles[index]}**\n\n" if titles[index] else ""
        if index in builds:
            text = step(index)
        elif index in runs:
            first = pages[runs[index][0]].number
            text = f"{text}\n\n_Built up over pages {first}–{page.number}: earlier pages say what each step adds._".strip()
        if not (head or text):
            # The heading stays, so the page can be linked and found for transcription.
            text = ("_Nothing on this page but the running footer._" if page.text.strip()
                    else "_No text on this page: it is a picture. See the original._")
        blocks.append(f"## Page {page.number}\n\n{notes.get(index, '')}{head}{text}".rstrip())
    return blocks, {}
