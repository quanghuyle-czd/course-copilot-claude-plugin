"""Turn a transcript or caption file into markdown, one section every few minutes.

Accepts caption files (SRT, WebVTT), plain text with a timestamp at the start of
lines, or text with no timestamps at all, which is kept as it is.
"""

import html
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from course_copilot import frontmatter

# Long enough to hold a thought, short enough that a search result points near the moment.
SECTION_SECONDS = 180

_CUE = re.compile(r"^\s*((?:\d+:)?\d{1,2}:\d{2})[.,]\d{3}\s*-->")
_STAMPED = re.compile(r"^\s*[\[(]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\])]?(?:\s*[-–:]\s*|\s+|$)(.*)$")
# Caption markup only: voice, class, styling, ruby and timestamp tags. Anything else in angle
# brackets is speech, such as the "<name>" in a syntax being read out, and is kept.
_TAG = re.compile(r"</?(?:v|c|i|b|u|lang|ruby|rt|font)(?:[.\s][^>]*)?>|<\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}>",
                  re.IGNORECASE)
_HEADING = re.compile(r"^#{1,6}\s", re.MULTILINE)
_CAPTION_NOISE = ("WEBVTT", "NOTE", "KIND:", "LANGUAGE:", "STYLE", "REGION")
MEDIA_SUFFIXES = (".mp4", ".webm", ".mov", ".m4v", ".mkv", ".mp3", ".m4a", ".ogg", ".wav")
# Sites whose pages are a player around a recording: fetching one yields menus and footers, not content.
_MEDIA_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com", "vimeo.com", "dailymotion.com", "twitch.tv",
                "tiktok.com", "loom.com", "wistia.com", "soundcloud.com", "open.spotify.com", "podcasts.apple.com")


def is_media(url: str) -> bool:
    """Whether a URL points at a video or audio recording rather than a page of text."""
    parts = urlsplit(url)
    host = parts.netloc.lower()
    return (any(host == name or host.endswith(f".{name}") for name in _MEDIA_HOSTS)
            or parts.path.lower().endswith(MEDIA_SUFFIXES))


def _seconds(stamp: str) -> int:
    total = 0
    for part in stamp.split(":"):
        total = total * 60 + int(part)
    return total


def clock(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def link_at(url: str, seconds: int) -> str | None:
    """A link that opens the source at this moment, for hosts where one is known to work."""
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.").removeprefix("m.")
    if host in ("youtube.com", "youtu.be", "music.youtube.com"):
        query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                 if key not in ("t", "start")]
        return urlunsplit(parts._replace(query=urlencode([*query, ("t", f"{seconds}s")])))
    if parts.fragment:
        return None
    if host == "vimeo.com" or host.endswith(".vimeo.com"):
        return urlunsplit(parts._replace(fragment=f"t={seconds}s"))
    if parts.path.lower().endswith(MEDIA_SUFFIXES):
        return urlunsplit(parts._replace(fragment=f"t={seconds}"))  # a direct media file
    return None


def _speech(line: str) -> str:
    """A caption line as markdown text: markup removed, entities decoded, a "<" kept visible."""
    return html.unescape(_TAG.sub("", line)).strip().replace("<", "\\<")


def _cues(text: str) -> list[tuple[int, str]] | None:
    """(start second, line of speech) pairs, or None when the text carries no timestamps."""
    lines = text.splitlines()
    cues: list[tuple[int, str]] = []

    if any(_CUE.match(line) for line in lines):  # SRT or WebVTT
        current = None
        for line in lines:
            if match := _CUE.match(line):
                current = _seconds(match.group(1))
                continue
            spoken = _speech(line)
            if current is None or not spoken or spoken.isdigit() or spoken.upper().startswith(_CAPTION_NOISE):
                continue
            if not cues or cues[-1][1] != spoken:  # rolling captions repeat the previous line
                cues.append((current, spoken))
        return cues or None

    stamped = [_STAMPED.match(line) for line in lines]
    if sum(1 for match in stamped if match) < 3:  # a stray "10:30" in prose is not a transcript
        return None
    current = 0
    for line, match in zip(lines, stamped):
        if match:
            current = _seconds(match.group(1))
            spoken = match.group(2).strip()
        else:
            spoken = line.strip()
        if spoken:
            cues.append((current, spoken))
    return cues or None


def to_markdown(text: str, url: str, title: str) -> str:
    try:
        _, text = frontmatter.split(text)
    except ValueError:
        pass
    text = text.strip()
    if _HEADING.search(text):
        return text  # already structured by whoever wrote it
    cues = _cues(text)
    if cues is None:
        return f"# {title}\n\n{text}"

    sections: list[tuple[int, list[str]]] = []
    for second, spoken in cues:
        if not sections or second - sections[-1][0] >= SECTION_SECONDS:
            sections.append((second, []))
        sections[-1][1].append(spoken)

    blocks = [f"# {title}"]
    for start, spoken in sections:
        blocks.append(f"## {clock(start)}")
        if moment := link_at(url, start):
            blocks.append(f"[Play from {clock(start)}]({moment})")
        blocks.append(" ".join(spoken))
    return "\n\n".join(blocks)
