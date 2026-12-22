"""Reading text files people made on any system."""

import codecs
from pathlib import Path


def decode(data: bytes) -> str:
    """The text of a file: UTF-8 or UTF-16 by its mark, else UTF-8, else the Windows code page older programs save in."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    text = data.decode("utf-8-sig", errors="replace")
    bad = text.count("\ufffd")
    # A stray broken byte in a UTF-8 file is not a reason to read all of it as something else.
    good = sum(char > "\x7f" for char in text) - bad if bad else 0
    return data.decode("cp1252", errors="replace") if bad > good else text


def read(path: Path) -> str:
    return decode(path.read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
